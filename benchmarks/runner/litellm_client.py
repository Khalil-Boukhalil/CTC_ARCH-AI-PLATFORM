from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from .models import redact_secrets


@dataclass
class TransportResponse:
    status_code: int
    headers: dict[str, str]
    body: dict[str, Any]


class Transport(Protocol):
    def request(self, method: str, path: str, payload: dict[str, Any] | None) -> TransportResponse: ...


class HttpTransport:
    def __init__(self, base_url: str, api_key: str, timeout_seconds: float = 180.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def request(self, method: str, path: str, payload: dict[str, Any] | None) -> TransportResponse:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/{path.lstrip('/')}", data=data, method=method,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8") or "{}")
                return TransportResponse(response.status, dict(response.headers.items()), body)
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                body = {"error": {"message": raw[:2000]}}
            return TransportResponse(error.code, dict(error.headers.items()), body)


class DockerExecTransport:
    """Reach unexposed LiteLLM from inside its container without exporting its key."""

    _SCRIPT = r'''
import json, os, sys, urllib.error, urllib.request
spec = json.load(sys.stdin)
base = spec["base_url"].rstrip("/")
data = None if spec.get("payload") is None else json.dumps(spec["payload"]).encode("utf-8")
req = urllib.request.Request(base + "/" + spec["path"].lstrip("/"), data=data,
    method=spec["method"], headers={"Authorization": "Bearer " + os.environ["LITELLM_MASTER_KEY"],
    "Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=spec["timeout"]) as res:
        raw = res.read().decode("utf-8")
        print(json.dumps({"status": res.status, "headers": dict(res.headers.items()),
            "body": json.loads(raw or "{}")}))
except urllib.error.HTTPError as exc:
    raw = exc.read().decode("utf-8", errors="replace")
    try: body = json.loads(raw)
    except json.JSONDecodeError: body = {"error": {"message": raw[:2000]}}
    print(json.dumps({"status": exc.code, "headers": dict(exc.headers.items()), "body": body}))
'''

    def __init__(self, container: str = "litellm", timeout_seconds: float = 180.0):
        self.container = container
        self.timeout_seconds = timeout_seconds

    def request(self, method: str, path: str, payload: dict[str, Any] | None) -> TransportResponse:
        spec = json.dumps({
            "base_url": "http://127.0.0.1:4000/v1",
            "method": method,
            "path": path,
            "payload": payload,
            "timeout": self.timeout_seconds,
        })
        try:
            completed = subprocess.run(
                ["docker", "exec", "-i", self.container, "python", "-c", self._SCRIPT],
                input=spec, text=True, capture_output=True,
                timeout=self.timeout_seconds + 10, check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as error:
            raise ConnectionError(f"Docker LiteLLM transport failed: {type(error).__name__}") from error
        if completed.returncode != 0:
            safe_error = redact_secrets(completed.stderr.strip())
            raise ConnectionError(f"Docker LiteLLM transport failed: {safe_error}")
        try:
            result = json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            raise ConnectionError("Docker LiteLLM transport returned invalid JSON") from error
        return TransportResponse(result["status"], result["headers"], result["body"])


@dataclass
class CompletionResult:
    status_code: int
    response: dict[str, Any]
    latency_ms: float
    retries: int
    settings: dict[str, Any]
    error: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    cost_usd: float | None


class LiteLLMClient:
    RETRYABLE = {408, 409, 429, 500, 502, 503, 504}

    def __init__(self, transport: Transport, max_retries: int = 2):
        self.transport = transport
        self.max_retries = max_retries

    @classmethod
    def from_environment(
        cls, *, base_url: str | None = None, docker_container: str = "litellm",
        timeout_seconds: float = 180.0, max_retries: int = 2,
    ) -> "LiteLLMClient":
        resolved_url = base_url or os.getenv("BENCHMARK_LITELLM_BASE_URL")
        if resolved_url:
            key = os.getenv("LITELLM_MASTER_KEY")
            if not key:
                raise ValueError("LITELLM_MASTER_KEY is required for direct HTTP transport")
            transport: Transport = HttpTransport(resolved_url, key, timeout_seconds)
        else:
            transport = DockerExecTransport(docker_container, timeout_seconds)
        return cls(transport, max_retries)

    def discover_models(self) -> list[dict[str, Any]]:
        response = self.transport.request("GET", "/models", None)
        if response.status_code >= 400:
            raise ConnectionError(f"LiteLLM model discovery returned HTTP {response.status_code}")
        return list(response.body.get("data", []))

    def model_info(self) -> list[dict[str, Any]]:
        # LiteLLM exposes pricing/capability metadata here when available.
        response = self.transport.request("GET", "/model/info", None)
        if response.status_code >= 400:
            return []
        return list(response.body.get("data", []))

    def complete(self, payload: dict[str, Any]) -> CompletionResult:
        started = time.perf_counter()
        response: TransportResponse | None = None
        retries = 0
        error_message: str | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.transport.request("POST", "/chat/completions", payload)
            except ConnectionError as error:
                error_message = str(error)
                if attempt == self.max_retries:
                    break
                retries += 1
                continue
            if response.status_code not in self.RETRYABLE or attempt == self.max_retries:
                break
            retries += 1
        latency_ms = round((time.perf_counter() - started) * 1000, 3)
        if response is None:
            return CompletionResult(
                status_code=0, response={}, latency_ms=latency_ms, retries=retries,
                settings=_safe_settings(payload), error=error_message or "connection_error",
                input_tokens=None, output_tokens=None, total_tokens=None, cost_usd=None,
            )
        body = redact_secrets(response.body)
        usage = body.get("usage", {}) if isinstance(body, dict) else {}
        if response.status_code >= 400:
            error_message = _extract_error(body, response.status_code)
        return CompletionResult(
            status_code=response.status_code,
            response=body,
            latency_ms=latency_ms,
            retries=retries,
            settings=_safe_settings(payload),
            error=error_message,
            input_tokens=_integer_or_none(usage.get("prompt_tokens")),
            output_tokens=_integer_or_none(usage.get("completion_tokens")),
            total_tokens=_integer_or_none(usage.get("total_tokens")),
            cost_usd=_extract_cost(response.headers, body),
        )


def _safe_settings(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        key: payload[key]
        for key in ("temperature", "max_tokens", "seed", "response_format")
        if key in payload
    }


def _integer_or_none(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _extract_error(body: dict[str, Any], status: int) -> str:
    value = body.get("error", {})
    if isinstance(value, dict):
        value = value.get("message") or value.get("type")
    return str(value or f"HTTP {status}")[:2000]


def _extract_cost(headers: dict[str, str], body: dict[str, Any]) -> float | None:
    lowered = {key.lower(): value for key, value in headers.items()}
    candidates = (
        lowered.get("x-litellm-response-cost"),
        body.get("response_cost"),
        body.get("usage", {}).get("cost") if isinstance(body.get("usage"), dict) else None,
    )
    for value in candidates:
        try:
            if value is not None:
                return float(value)
        except (TypeError, ValueError):
            pass
    return None
