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

DEFAULT_MODEL_DISPLAY_NAMES = {
    "ctc-openai": "GPT-5.6 Luna",
    "ctc-openai-sol": "GPT-5.6 Sol",
    "ctc-openai-image": "GPT Image 2.5 Sunburst",
    "ctc-qwen-small": "Qwen Small",
    "ctc-qwen-flash": "Qwen Flash",
    "ctc-qwen-balanced": "Qwen Balanced",
    "ctc-qwen-strong": "Qwen Strong",
    "ctc-gemini": "Gemini",
    "ctc-claude-sonnet": "Claude Sonnet",
    "ctc-claude-opus": "Claude Opus 5",
}


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. Model aliases refer to entries in LiteLLM."""

    litellm_base_url: str = "http://litellm:4000/v1"
    public_model_name: str = "ctc-arch-auto"
    small_model: str = "ctc-qwen-small"
    strong_model: str = "ctc-qwen-strong"
    image_model: str = "ctc-openai-image"
    image_provider: str = "openai"
    image_edit_max_bytes: int = 30 * 1024 * 1024
    artifact_model: str = "ctc-claude-opus"
    router_internal_api_key: str = ""
    litellm_api_key: str = ""
    long_prompt_words: int = 100
    upstream_connect_timeout_seconds: float = 10.0
    upstream_response_timeout_seconds: float = 180.0
    intelligent_routing_enabled: bool = False
    intelligent_routing_version: str = "v1"
    image_prompts_in_chat: str = "text"
    router_policy_path: str = ""
    router_evidence_path: str = ""
    artifact_specialist_experiment_enabled: bool = False
    category_routes: dict[TaskCategory, str] = field(
        default_factory=lambda: DEFAULT_CATEGORY_ROUTES.copy()
    )
    model_display_names: dict[str, str] = field(
        default_factory=lambda: DEFAULT_MODEL_DISPLAY_NAMES.copy()
    )

    @classmethod
    def from_environment(cls) -> "Settings":
        routes = DEFAULT_CATEGORY_ROUTES.copy()
        raw_routes = os.getenv("CATEGORY_ROUTES_JSON")
        if raw_routes:
            configured = json.loads(raw_routes)
            for category, model_tier in configured.items():
                routes[TaskCategory(category)] = model_tier

        display_names = DEFAULT_MODEL_DISPLAY_NAMES.copy()
        raw_display_names = os.getenv("MODEL_DISPLAY_NAMES_JSON")
        if raw_display_names:
            configured_display_names = json.loads(raw_display_names)
            if not isinstance(configured_display_names, dict):
                raise ValueError("MODEL_DISPLAY_NAMES_JSON must be a JSON object")
            for alias, display_name in configured_display_names.items():
                if not isinstance(alias, str) or not isinstance(display_name, str):
                    raise ValueError("Model display-name entries must be strings")
                display_name = display_name.strip()
                if not display_name or len(display_name) > 80 or not display_name.isprintable():
                    raise ValueError("Model display names must be 1-80 printable characters")
                display_names[alias] = display_name

        return cls(
            litellm_base_url=os.getenv(
                "LITELLM_BASE_URL", "http://litellm:4000/v1"
            ).rstrip("/"),
            public_model_name=os.getenv("PUBLIC_MODEL_NAME", "ctc-arch-auto"),
            small_model=os.getenv("SMALL_MODEL", "ctc-qwen-small"),
            strong_model=os.getenv("STRONG_MODEL", "ctc-qwen-strong"),
            image_model=os.getenv("IMAGE_MODEL", "ctc-openai-image"),
            image_provider=os.getenv("IMAGE_PROVIDER", "openai"),
            image_edit_max_bytes=int(
                os.getenv("IMAGE_EDIT_MAX_BYTES", str(30 * 1024 * 1024))
            ),
            artifact_model=os.getenv("ARTIFACT_MODEL", "ctc-claude-opus"),
            router_internal_api_key=os.getenv("ROUTER_INTERNAL_API_KEY", ""),
            litellm_api_key=os.getenv("LITELLM_API_KEY", ""),
            long_prompt_words=int(os.getenv("LONG_PROMPT_WORDS", "100")),
            upstream_connect_timeout_seconds=float(
                os.getenv("UPSTREAM_CONNECT_TIMEOUT_SECONDS", "10")
            ),
            upstream_response_timeout_seconds=float(
                os.getenv("UPSTREAM_RESPONSE_TIMEOUT_SECONDS", "180")
            ),
            intelligent_routing_enabled=_environment_bool(
                "INTELLIGENT_ROUTING_ENABLED", False
            ),
            intelligent_routing_version=_environment_choice(
                "INTELLIGENT_ROUTING_VERSION", "v1", ("v1", "v2")
            ),
            image_prompts_in_chat=_environment_choice(
                "IMAGE_PROMPTS_IN_CHAT", "text", ("text", "reject")
            ),
            router_policy_path=os.getenv("ROUTER_POLICY_PATH", ""),
            router_evidence_path=os.getenv("ROUTER_EVIDENCE_PATH", ""),
            artifact_specialist_experiment_enabled=_environment_bool(
                "ARTIFACT_SPECIALIST_EXPERIMENT_ENABLED", False
            ),
            category_routes=routes,
            model_display_names=display_names,
        )

    def resolve_model(self, model_tier_or_alias: str) -> str:
        if model_tier_or_alias == "small":
            return self.small_model
        if model_tier_or_alias == "strong":
            return self.strong_model
        return model_tier_or_alias

    def model_display_name(self, model_alias: str) -> str | None:
        """Return only explicitly approved UI text; never expose an unknown alias."""
        return self.model_display_names.get(model_alias)


def _environment_choice(name: str, default: str, choices: tuple[str, ...]) -> str:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    normalized = value.strip().casefold()
    if normalized not in choices:
        raise ValueError(f"{name} must be one of {', '.join(choices)}")
    return normalized


def _environment_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().casefold()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false")
