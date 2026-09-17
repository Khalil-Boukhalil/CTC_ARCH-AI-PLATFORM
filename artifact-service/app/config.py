from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. No provider credential lives here: the service
    only ever talks to the internal AI Router, which enforces the configured
    specialist alias and executes it through LiteLLM."""

    router_base_url: str = "http://ai-router:8000/v1"
    router_api_key: str = ""
    internal_api_key: str = ""
    artifact_model: str = "ctc-claude-opus"
    max_context_messages: int = 12
    max_context_chars: int = 60_000
    max_completion_tokens: int = 6000
    spec_repair_attempts: int = 1
    router_timeout_seconds: float = 240.0
    max_artifact_bytes: int = 15 * 1024 * 1024

    @classmethod
    def from_environment(cls) -> "Settings":
        return cls(
            router_base_url=os.getenv("AI_ROUTER_BASE_URL", "http://ai-router:8000/v1").rstrip("/"),
            router_api_key=os.getenv("AI_ROUTER_API_KEY", ""),
            internal_api_key=os.getenv("ARTIFACT_INTERNAL_API_KEY", ""),
            artifact_model=os.getenv("ARTIFACT_MODEL", "ctc-claude-opus"),
            max_context_messages=int(os.getenv("ARTIFACT_MAX_CONTEXT_MESSAGES", "12")),
            max_context_chars=int(os.getenv("ARTIFACT_MAX_CONTEXT_CHARS", "60000")),
            max_completion_tokens=int(os.getenv("ARTIFACT_MAX_COMPLETION_TOKENS", "6000")),
            spec_repair_attempts=int(os.getenv("ARTIFACT_SPEC_REPAIR_ATTEMPTS", "1")),
            router_timeout_seconds=float(os.getenv("ARTIFACT_ROUTER_TIMEOUT_SECONDS", "240")),
            max_artifact_bytes=int(os.getenv("ARTIFACT_MAX_BYTES", str(15 * 1024 * 1024))),
        )
