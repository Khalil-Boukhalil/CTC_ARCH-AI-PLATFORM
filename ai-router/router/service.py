from __future__ import annotations

from pathlib import PurePath
from typing import Any

from .classifier import classify
from .complexity import ComplexityEngine, ComplexityInput
from .complexity_v2 import ComplexityEngineV2
from .config import Settings
from .model_scoring import DEFAULT_EVIDENCE_PATH, BenchmarkEvidenceStore, DynamicModelScorer
from .models import Modality, RoutingDecision, TaskCategory
from .modality import classify_modality
from .policy import DEFAULT_POLICY_PATH, DEFAULT_POLICY_PATH_V2, RouterPolicy
from .rules import DETAIL_SIGNALS
from .task_classifier import classify_task


class ImageGenerationRequiresImageEndpoint(ValueError):
    pass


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
                if isinstance(part, dict) and part.get("type") in {"text", "input_text"}
            )
    return ""


def extract_context_text(messages: list[dict]) -> str:
    texts: list[str] = []
    for message in messages[:-1]:
        content = message.get("content", "")
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            texts.extend(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") in {"text", "input_text"}
            )
    return "\n".join(texts)


def request_has_image(messages: list[dict]) -> bool:
    return any(
        isinstance(part, dict)
        and part.get("type") in {"image_url", "input_image", "image"}
        for message in messages
        if isinstance(message.get("content"), list)
        for part in message["content"]
    )


def extract_file_metadata(payload: dict[str, Any]) -> tuple[tuple[str, ...], int]:
    names: list[str] = []
    total_bytes = 0
    for key in ("files", "attachments"):
        values = payload.get(key, [])
        if not isinstance(values, list):
            continue
        for item in values:
            if isinstance(item, str):
                names.append(PurePath(item).name)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("filename") or item.get("path")
                if isinstance(name, str):
                    names.append(PurePath(name).name)
                size = item.get("size") or item.get("bytes")
                if isinstance(size, (int, float)) and size > 0:
                    total_bytes += int(size)
    return tuple(names), total_bytes


class RoutingService:
    """Intelligent router. The engine version is selected by configuration:

    * ``v1`` (default): six-component complexity engine and the V1 policy.
    * ``v2``: eight-component Complexity Engine V2 and the V2 policy, which may
      additionally enable Pareto tiering and evidence-based vision eligibility.

    Both policies ship in the image, so switching versions is a restart with a
    different environment value; no rebuild is required.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self.router_version = settings.intelligent_routing_version
        if settings.router_policy_path:
            policy_path = settings.router_policy_path
        elif self.router_version == "v2":
            policy_path = DEFAULT_POLICY_PATH_V2
        else:
            policy_path = DEFAULT_POLICY_PATH
        self.policy = RouterPolicy.load(policy_path)
        if self.policy.complexity_engine == "v2":
            self.complexity_engine: ComplexityEngine | ComplexityEngineV2 = ComplexityEngineV2(self.policy)
        else:
            self.complexity_engine = ComplexityEngine(self.policy)
        self.evidence = BenchmarkEvidenceStore.load(
            settings.router_evidence_path or DEFAULT_EVIDENCE_PATH
        )
        self.model_scorer = DynamicModelScorer(self.policy, self.evidence)

    def decide(
        self,
        prompt: str,
        *,
        messages: list[dict] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> RoutingDecision:
        if not self.settings.intelligent_routing_enabled:
            return self._legacy_decide(prompt)
        return self._intelligent_decide(
            prompt,
            messages=messages or [{"role": "user", "content": prompt}],
            payload=payload or {},
        )

    def preview(
        self,
        prompt: str,
        *,
        messages: list[dict] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> RoutingDecision:
        return self._intelligent_decide(
            prompt,
            messages=messages or [{"role": "user", "content": prompt}],
            payload=payload or {},
        )

    def _legacy_decide(self, prompt: str) -> RoutingDecision:
        classification = classify(prompt)
        route = self.settings.category_routes[classification.category]
        reasons = [classification.reason]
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

    def _intelligent_decide(
        self,
        prompt: str,
        *,
        messages: list[dict],
        payload: dict[str, Any],
    ) -> RoutingDecision:
        modality = (
            Modality.IMAGE_ANALYSIS
            if request_has_image(messages)
            else classify_modality(prompt).modality
        )
        modality_guard = None
        if modality == Modality.IMAGE_GENERATION:
            # Open WebUI dispatches image generation to /v1/images/generations
            # *before* the chat completion and then continues the chat so the
            # model can narrate the outcome; its background tasks (title, tags,
            # retrieval queries) also embed chat history that may contain image
            # wording. Rejecting those completions broke both flows, so the
            # default policy routes them as text and records the guard decision.
            # IMAGE_PROMPTS_IN_CHAT=reject restores the strict V1 behaviour.
            if self.settings.image_prompts_in_chat == "reject":
                raise ImageGenerationRequiresImageEndpoint(
                    "image generation must use /v1/images/generations"
                )
            modality = Modality.TEXT
            modality_guard = "image_prompt_routed_as_text"
        input_files, file_bytes = extract_file_metadata(payload)
        task = classify_task(prompt, modality=modality, input_files=input_files)
        complexity = self.complexity_engine.score(ComplexityInput(
            prompt=prompt,
            context_text=extract_context_text(messages),
            input_files=input_files,
            approximate_file_bytes=file_bytes,
        ))
        candidates, dynamic_weights = self.model_scorer.rank(
            category=task.category.value,
            difficulty=complexity.difficulty,
            complexity_score=complexity.final_score,
            modality=modality,
            specialist_enabled=self.settings.artifact_specialist_experiment_enabled,
        )
        eligible = [candidate for candidate in candidates if candidate.eligible]
        common = {
            "modality": modality,
            "category_confidence": task.confidence,
            "complexity": complexity.as_dict(),
            "dynamic_weights": dynamic_weights,
            "candidates": tuple(candidate.as_dict() for candidate in candidates),
            "intelligent_routing": True,
            "router_version": self.router_version,
            "policy_version": self.policy.version,
            "modality_guard": modality_guard,
        }
        if len(eligible) < 2:
            legacy = self._legacy_decide(prompt)
            return RoutingDecision(
                category=task.category,
                selected_model=legacy.selected_model,
                fallback_model=legacy.fallback_model,
                reason="intelligent routing had fewer than two eligible models; "
                "used legacy availability path",
                **common,
            )
        primary, fallback = eligible[:2]
        margin = round((primary.score or 0.0) - (fallback.score or 0.0), 4)
        return RoutingDecision(
            category=task.category,
            selected_model=primary.model,
            fallback_model=fallback.model,
            reason=(
                f"highest dynamic benchmark score {primary.score:.4f}; "
                f"{primary.evidence_basis} evidence n={primary.evidence_sample_size}; "
                f"quality gate={self.policy.quality_gate:.1f}; "
                f"margin over {fallback.model}={margin:.4f}"
            ),
            evidence_basis=primary.evidence_basis,
            evidence_sample_size=primary.evidence_sample_size,
            evidence_confidence=primary.confidence,
            specialist_override=primary.specialist_override,
            score_margin=margin,
            **common,
        )
