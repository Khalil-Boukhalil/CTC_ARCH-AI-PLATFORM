"""Obtain an artifact specification from the routed model via the AI Router.

The configured artifact specialist is executed through the AI Router's trusted
internal artifact endpoint, so LiteLLM accounting and actual-model attribution
remain centralized. This client only builds the planning conversation, parses
the JSON answer and validates it (with a bounded repair loop).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import ValidationError

from .config import Settings
from .editing import EditPlan
from .prompts import edit_repair_prompt, edit_system_prompt, repair_prompt, system_prompt
from .schema import LIMITS, SpecEnvelope

FORWARDED_USER_HEADERS = (
    "x-openwebui-user-id", "x-openwebui-user-name", "x-openwebui-user-email",
    "x-openwebui-user-role", "x-openwebui-chat-id", "x-request-id",
)


class SpecificationError(Exception):
    """The model did not produce a valid artifact specification."""

    def __init__(self, message: str, attempts: int, last_errors: str = ""):
        super().__init__(message)
        self.attempts = attempts
        self.last_errors = last_errors


class RouterUnavailable(Exception):
    pass


class BudgetBlocked(RouterUnavailable):
    """The AI Router refused the paid call because a budget limit applies.

    Carries the router's employee-safe error body so the block is reported as a
    budget decision instead of a generic upstream failure, and so the repair
    loop never retries it.
    """

    def __init__(self, status_code: int, body: dict):
        super().__init__(f"router budget block HTTP {status_code}")
        self.status_code = status_code
        self.body = body


@dataclass
class SpecResult:
    envelope: SpecEnvelope
    model_display_name: str | None
    attempts: int
    usage: dict[str, Any] | None = None
    raw_json_bytes: int = 0
    router_metadata: dict[str, Any] = field(default_factory=dict)


def extract_json_object(text: str) -> dict[str, Any]:
    """Locate the outermost JSON object in a model reply (fences tolerated)."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty model reply")
    stripped = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE | re.MULTILINE)
    start, end = stripped.find("{"), stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("no JSON object found in model reply")
    candidate = stripped[start:end + 1]
    if len(candidate.encode("utf-8")) > LIMITS["spec_json_bytes"]:
        raise ValueError("specification JSON exceeds the size limit")
    parsed = json.loads(candidate)
    if not isinstance(parsed, dict):
        raise ValueError("specification must be a JSON object")
    return parsed


def coerce_envelope(parsed: dict[str, Any], artifact_type: str) -> SpecEnvelope:
    """Validate; tolerate a bare spec (no envelope) and a missing artifact_type."""
    payload = parsed if "spec" in parsed else {"spec": parsed}
    spec = payload.get("spec")
    if isinstance(spec, dict) and "artifact_type" not in spec:
        spec = {**spec, "artifact_type": artifact_type}
        payload = {"spec": spec}
    envelope = SpecEnvelope.model_validate(payload)
    if envelope.spec.artifact_type != artifact_type:
        raise ValueError(f"model produced a {envelope.spec.artifact_type} spec but {artifact_type} was requested")
    return envelope


def _trim_context(messages: list[dict[str, Any]], settings: Settings) -> list[dict[str, Any]]:
    """Keep the tail of the conversation (user/assistant only) within bounds."""
    kept: list[dict[str, Any]] = []
    budget = settings.max_context_chars
    for message in reversed(messages):
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        content = message.get("content", "")
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("type") in ("text", "input_text")
            )
        if not isinstance(content, str):
            continue
        if len(content) > budget:
            content = content[-budget:]
        kept.append({"role": role, "content": content})
        budget -= len(content)
        if len(kept) >= settings.max_context_messages or budget <= 0:
            break
    return list(reversed(kept))


class RouterSpecClient:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(settings.router_timeout_seconds, connect=10.0))
        self._owns_client = client is None

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    async def _complete(self, messages: list[dict[str, Any]], user_headers: dict[str, str]) -> tuple[str, str | None, dict | None, dict]:
        headers = {"Authorization": f"Bearer {self.settings.router_api_key}", "Content-Type": "application/json"}
        headers.update({key: value for key, value in user_headers.items() if key.lower() in FORWARDED_USER_HEADERS})
        payload = {
            "model": self.settings.artifact_model,
            "messages": messages,
            "stream": False,
            "max_completion_tokens": self.settings.max_completion_tokens,
        }
        try:
            response = await self.client.post(f"{self.settings.router_base_url}/artifacts/completions", json=payload, headers=headers)
        except httpx.HTTPError as error:
            raise RouterUnavailable(type(error).__name__) from error
        if response.status_code in (402, 503):
            try:
                error_body = response.json()
            except ValueError:
                error_body = None
            error = error_body.get("error") if isinstance(error_body, dict) else None
            if isinstance(error, dict) and str(error.get("type", "")).startswith("ctc_budget_"):
                raise BudgetBlocked(response.status_code, {"error": {
                    "message": error.get("message"), "type": error.get("type"), "code": error.get("code"),
                }})
        if response.status_code >= 400:
            raise RouterUnavailable(f"router returned HTTP {response.status_code}")
        body = response.json()
        try:
            text = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise RouterUnavailable("router response had no message content") from error
        model_display = body.get("model") if isinstance(body.get("model"), str) else None
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else None
        metadata = {
            "provider": response.headers.get("x-litellm-provider"),
            "request_id": response.headers.get("x-request-id"),
        }
        return text, model_display, usage, metadata

    async def plan(self, *, artifact_type: str, messages: list[dict[str, Any]], user_headers: dict[str, str]) -> SpecResult:
        conversation = [{"role": "system", "content": system_prompt(artifact_type)}, *_trim_context(messages, self.settings)]
        attempts = 0
        last_errors = ""
        usage_total: dict[str, Any] | None = None
        model_display: str | None = None
        metadata: dict[str, Any] = {}
        while attempts <= self.settings.spec_repair_attempts:
            attempts += 1
            text, model_display, usage, metadata = await self._complete(conversation, user_headers)
            if usage:
                usage_total = usage if usage_total is None else {
                    key: (usage_total.get(key, 0) or 0) + (usage.get(key, 0) or 0)
                    for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                }
            try:
                parsed = extract_json_object(text)
                envelope = coerce_envelope(parsed, artifact_type)
                return SpecResult(
                    envelope=envelope, model_display_name=model_display, attempts=attempts,
                    usage=usage_total, raw_json_bytes=len(text.encode("utf-8")), router_metadata=metadata,
                )
            except (ValueError, ValidationError, json.JSONDecodeError) as error:
                last_errors = _describe(error)
                conversation = conversation + [
                    {"role": "assistant", "content": text[:20000]},
                    {"role": "user", "content": repair_prompt(last_errors)},
                ]
        raise SpecificationError("model did not produce a valid artifact specification", attempts, last_errors)

    async def plan_edit(
        self, *, artifact_type: str, inventory: dict[str, Any], messages: list[dict[str, Any]],
        user_headers: dict[str, str],
    ) -> tuple[EditPlan, str | None, dict | None, int]:
        inventory_json = json.dumps(inventory, ensure_ascii=False, separators=(",", ":"))
        if len(inventory_json) > self.settings.max_context_chars:
            inventory_json = inventory_json[: self.settings.max_context_chars]
        conversation = [
            {"role": "system", "content": edit_system_prompt(artifact_type, inventory_json)},
            *_trim_context(messages, self.settings),
        ]
        attempts = 0
        last_errors = ""
        while attempts <= self.settings.spec_repair_attempts:
            attempts += 1
            text, model_display, usage, _ = await self._complete(conversation, user_headers)
            try:
                parsed = extract_json_object(text)
                plan = EditPlan.model_validate(parsed)
                if plan.artifact_type != artifact_type:
                    raise ValueError("edit plan artifact type mismatch")
                plan.typed_operations()
                return plan, model_display, usage, attempts
            except (ValueError, ValidationError, json.JSONDecodeError) as error:
                last_errors = _describe(error)
                conversation.extend([
                    {"role": "assistant", "content": text[:20000]},
                    {"role": "user", "content": edit_repair_prompt(last_errors)},
                ])
        raise SpecificationError("model did not produce a valid edit plan", attempts, last_errors)


def _describe(error: Exception) -> str:
    if isinstance(error, ValidationError):
        lines = []
        for item in error.errors()[:25]:
            location = ".".join(str(part) for part in item.get("loc", ()))
            lines.append(f"- {location}: {item.get('msg')}")
        return "\n".join(lines)
    return f"- {error}"
