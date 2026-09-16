from __future__ import annotations

import json
import subprocess
import uuid
from dataclasses import dataclass
from typing import Any


SANDBOX_IMAGE = "ghcr.io/berriai/litellm@sha256:aded103a25605460bd6338fee6ba0bdbecfc548a27b59a1710f591c91671b47a"
HARNESS = r'''
import json, sys
spec = json.load(sys.stdin)
safe_builtins = {name: getattr(__builtins__, name) for name in (
    "abs", "all", "any", "bool", "dict", "enumerate", "float", "int", "len",
    "list", "max", "min", "range", "round", "set", "sorted", "str", "sum",
    "tuple", "zip", "ValueError", "TypeError"
)}
namespace = {"__builtins__": safe_builtins}
results = []
try:
    exec(compile(spec["code"], "<model-response>", "exec"), namespace, namespace)
    function = namespace[spec["function"]]
    for index, case in enumerate(spec["cases"]):
        try:
            actual = function(*case.get("args", []), **case.get("kwargs", {}))
            actual_json = json.loads(json.dumps(actual, sort_keys=True))
            passed = "expected" in case and actual_json == case["expected"]
            results.append({"index": index, "passed": passed, "actual": actual_json})
        except Exception as exc:
            passed = case.get("raises") == type(exc).__name__
            results.append({"index": index, "passed": passed, "raised": type(exc).__name__})
except Exception as exc:
    results.append({"index": -1, "passed": False, "raised": type(exc).__name__})
print(json.dumps({"results": results}))
'''


@dataclass
class SandboxResult:
    checks: list[dict[str, Any]]
    error: str | None = None


def run_python_function_tests(code: str, spec: dict[str, Any], timeout_seconds: float = 8.0) -> SandboxResult:
    """Execute untrusted generated code in an ephemeral, networkless Docker sandbox."""
    container_name = f"ctc-benchmark-{uuid.uuid4().hex[:12]}"
    command = [
        "docker", "run", "--rm", "--name", container_name,
        "--network", "none", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--pids-limit", "64",
        "--memory", "128m", "--cpus", "0.5", "-i", "--entrypoint", "python",
        SANDBOX_IMAGE, "-I", "-c", HARNESS,
    ]
    payload = json.dumps({"code": code, **spec})
    try:
        completed = subprocess.run(
            command, input=payload, text=True, capture_output=True,
            timeout=timeout_seconds, check=False,
        )
    except subprocess.TimeoutExpired:
        subprocess.run(
            ["docker", "rm", "-f", container_name], capture_output=True,
            text=True, timeout=5, check=False,
        )
        return SandboxResult([], "sandbox_timeout")
    except OSError:
        return SandboxResult([], "docker_unavailable")
    if completed.returncode != 0:
        return SandboxResult([], f"sandbox_exit_{completed.returncode}")
    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return SandboxResult([], "sandbox_invalid_output")
    return SandboxResult([
        {
            "check": f"python_function_case:{item.get('index')}",
            "passed": bool(item.get("passed")),
            "actual": item.get("actual"),
            "raised": item.get("raised"),
        }
        for item in result.get("results", [])
    ])
