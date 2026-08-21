import json
import os
from dataclasses import dataclass, field

from .models import TaskCategory


DEFAULT_CATEGORY_ROUTES = {
    TaskCategory.GENERAL: "small",
    TaskCategory.WRITING: "small",
    TaskCategory.DOCUMENT: "strong",
    TaskCategory.CODING: "strong",
    TaskCategory.REASONING: "strong",
    TaskCategory.ANALYSIS: "strong",
}


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. Model aliases refer to entries in LiteLLM."""

    litellm_base_url: str = "http://litellm:4000/v1"
    public_model_name: str = "ctc-arch-auto"
    small_model: str = "ctc-qwen-small"
    strong_model: str = "ctc-qwen-strong"
    long_prompt_words: int = 100
    upstream_connect_timeout_seconds: float = 10.0
    upstream_response_timeout_seconds: float = 180.0
    category_routes: dict[TaskCategory, str] = field(
        default_factory=lambda: DEFAULT_CATEGORY_ROUTES.copy()
    )

    @classmethod
    def from_environment(cls) -> "Settings":
        routes = DEFAULT_CATEGORY_ROUTES.copy()
        raw_routes = os.getenv("CATEGORY_ROUTES_JSON")
        if raw_routes:
            configured = json.loads(raw_routes)
            for category, model_tier in configured.items():
                routes[TaskCategory(category)] = model_tier

        return cls(
            litellm_base_url=os.getenv(
                "LITELLM_BASE_URL", "http://litellm:4000/v1"
            ).rstrip("/"),
            public_model_name=os.getenv("PUBLIC_MODEL_NAME", "ctc-arch-auto"),
            small_model=os.getenv("SMALL_MODEL", "ctc-qwen-small"),
            strong_model=os.getenv("STRONG_MODEL", "ctc-qwen-strong"),
            long_prompt_words=int(os.getenv("LONG_PROMPT_WORDS", "100")),
            upstream_connect_timeout_seconds=float(
                os.getenv("UPSTREAM_CONNECT_TIMEOUT_SECONDS", "10")
            ),
            upstream_response_timeout_seconds=float(
                os.getenv("UPSTREAM_RESPONSE_TIMEOUT_SECONDS", "180")
            ),
            category_routes=routes,
        )

    def resolve_model(self, model_tier_or_alias: str) -> str:
        if model_tier_or_alias == "small":
            return self.small_model
        if model_tier_or_alias == "strong":
            return self.strong_model
        return model_tier_or_alias

