from .classifier import classify
from .config import Settings
from .models import RoutingDecision, TaskCategory
from .rules import DETAIL_SIGNALS


def extract_latest_user_prompt(messages: list[dict]) -> str:
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return " ".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            )
    return ""


class RoutingService:
    def __init__(self, settings: Settings):
        self.settings = settings

    def decide(self, prompt: str) -> RoutingDecision:
        classification = classify(prompt)
        route = self.settings.category_routes[classification.category]
        reasons = [classification.reason]

        # Length is a simple secondary heuristic for otherwise light tasks.
        if (
            classification.category in (TaskCategory.GENERAL, TaskCategory.WRITING)
            and classification.word_count >= self.settings.long_prompt_words
        ):
            route = "strong"
            reasons.append(
                f"prompt has {classification.word_count} words "
                f"(threshold: {self.settings.long_prompt_words})"
            )
        elif (
            classification.category == TaskCategory.WRITING
            and any(pattern.search(prompt) for pattern in DETAIL_SIGNALS)
        ):
            route = "strong"
            reasons.append("detailed writing requested")

        selected_model = self.settings.resolve_model(route)
        fallback_model = (
            self.settings.strong_model
            if selected_model == self.settings.small_model
            else self.settings.small_model
        )
        return RoutingDecision(
            category=classification.category,
            selected_model=selected_model,
            fallback_model=fallback_model,
            reason="; ".join(reasons),
        )

