from __future__ import annotations

import ast
import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from benchmarks.runner.models import BenchmarkCase
from benchmarks.scoring.code_sandbox import run_python_function_tests


@dataclass
class EvaluationResult:
    method: str
    deterministic_score: float | None
    passed_checks: int
    total_checks: int
    details: list[dict[str, Any]]
    human_score: float | None = None
    llm_judge_score: float | None = None
    manual_review_required: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def response_text(response: dict[str, Any]) -> str:
    try:
        content = response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    return str(content)


def parse_json_response(text: str) -> Any:
    stripped = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", stripped, re.DOTALL | re.IGNORECASE)
    if fenced:
        stripped = fenced.group(1)
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start_candidates = [position for position in (stripped.find("{"), stripped.find("[")) if position >= 0]
        if not start_candidates:
            raise
        start = min(start_candidates)
        decoder = json.JSONDecoder()
        value, _ = decoder.raw_decode(stripped[start:])
        return value


def evaluate(
    case: BenchmarkCase, response: dict[str, Any], *, execute_code_tests: bool = False
) -> EvaluationResult:
    if not case.supports_automatic_evaluation:
        return EvaluationResult(
            method="manual_rubric", deterministic_score=None, passed_checks=0,
            total_checks=0, details=[], manual_review_required=True,
        )
    text = response_text(response)
    rules = case.evaluation
    checks: list[dict[str, Any]] = []
    parsed: Any = None
    if rules.get("json") or rules.get("exact_paths") or rules.get("required_paths"):
        try:
            parsed = parse_json_response(text)
            checks.append({"check": "valid_json", "passed": True})
        except (json.JSONDecodeError, ValueError):
            checks.append({"check": "valid_json", "passed": False})
    for path, expected in rules.get("exact_paths", {}).items():
        actual, found = _get_path(parsed, path)
        tolerance = float(rules.get("numeric_tolerance", 0.0))
        passed = found and _equal(actual, expected, tolerance)
        checks.append({"check": f"exact:{path}", "passed": passed, "expected": expected, "actual": actual})
    for path in rules.get("required_paths", []):
        actual, found = _get_path(parsed, path)
        checks.append({"check": f"required:{path}", "passed": found and actual not in (None, "")})
    lowered = text.casefold()
    for fact in rules.get("contains_all", case.expected_facts):
        checks.append({"check": f"contains:{fact}", "passed": fact.casefold() in lowered})
    for group in rules.get("contains_any", []):
        checks.append({"check": f"contains_any:{group}", "passed": any(str(item).casefold() in lowered for item in group)})
    for forbidden in rules.get("forbidden", []):
        checks.append({"check": f"forbidden:{forbidden}", "passed": forbidden.casefold() not in lowered})
    if "python_ast" in rules:
        code = _extract_code(text)
        checks.extend(_check_python_ast(code, rules["python_ast"]))
        if execute_code_tests and "python_function_tests" in rules:
            sandbox = run_python_function_tests(code, rules["python_function_tests"])
            checks.extend(sandbox.checks)
            if sandbox.error:
                checks.append({"check": "python_sandbox", "passed": False, "error": sandbox.error})
    passed = sum(1 for check in checks if check["passed"])
    total = len(checks)
    score = round(10.0 * passed / total, 4) if total else None
    return EvaluationResult(
        method="deterministic", deterministic_score=score,
        passed_checks=passed, total_checks=total, details=checks,
        manual_review_required=bool(case.rubric) or (
            "python_function_tests" in rules and not execute_code_tests
        ),
    )


def _get_path(value: Any, path: str) -> tuple[Any, bool]:
    current = value
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None, False
    return current, True


def _equal(actual: Any, expected: Any, tolerance: float) -> bool:
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return abs(float(actual) - float(expected)) <= tolerance
    return actual == expected


def _extract_code(text: str) -> str:
    match = re.search(r"```(?:python)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    return match.group(1) if match else text


def _check_python_ast(code: str, spec: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return [{"check": "python_syntax", "passed": False}]
    checks = [{"check": "python_syntax", "passed": True}]
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    for name in spec.get("required_functions", []):
        checks.append({"check": f"function:{name}", "passed": name in functions})
    imports = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [ast.alias(name=node.module or "")])
    }
    for forbidden in spec.get("forbidden_imports", []):
        checks.append({"check": f"forbidden_import:{forbidden}", "passed": forbidden not in imports})
    return checks
