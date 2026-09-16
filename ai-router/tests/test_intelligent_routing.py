import copy

import pytest

from router.complexity import ComplexityEngine, ComplexityInput
from router.config import Settings
from router.model_scoring import BenchmarkEvidenceStore, DynamicModelScorer
from router.models import Modality
from router.policy import RouterPolicy
from router.service import ImageGenerationRequiresImageEndpoint, RoutingService


policy = RouterPolicy.load()
engine = ComplexityEngine(policy)


def test_complexity_score_and_components_are_bounded():
    result = engine.score(ComplexityInput(
        "Analyze, optimize, reconcile, calculate and explain every dependency.",
        input_files=("a.csv", "b.xlsx", "c.pdf"),
        approximate_file_bytes=4_000_000,
    ))
    assert 0 <= result.final_score <= 100
    assert all(0 <= value <= 100 for value in vars(result.components).values())


@pytest.mark.parametrize("score", [0, 1, 25, 50, 75, 99, 100])
def test_dynamic_weights_are_non_negative_and_sum_to_one(score):
    weights = policy.dynamic_weights.at(score)
    assert all(value >= 0 for value in weights.values())
    assert sum(weights.values()) == pytest.approx(1.0)


def test_token_size_alone_cannot_force_critical():
    result = engine.score(ComplexityInput("Summarize this document: " + "word " * 5000))
    assert result.components.tokens > 60
    assert result.difficulty != "critical"


def test_short_reasoning_heavy_prompt_can_be_hard():
    result = engine.score(ComplexityInput(
        "Exactly one statement is true. Resolve the contradiction, infer the valid "
        "option, prove why the others fail, and satisfy all constraints."
    ))
    assert result.estimated_tokens < 100
    assert result.difficulty in {"hard", "critical"}


def test_long_simple_summary_is_not_critical():
    result = engine.score(ComplexityInput("Summarize: " + "plain text " * 3000))
    assert result.difficulty != "critical"


def test_multi_file_multi_step_analysis_raises_complexity():
    simple = engine.score(ComplexityInput("Summarize this file.", input_files=("a.txt",)))
    complex_result = engine.score(ComplexityInput(
        "Analyze and compare the files, reconcile totals, calculate variances, then recommend an option.",
        input_files=("a.csv", "b.xlsx", "c.pdf"),
    ))
    assert complex_result.components.files > simple.components.files
    assert complex_result.components.task_depth > simple.components.task_depth
    assert complex_result.final_score > simple.final_score


def test_math_heavy_qs_scores_math_component():
    result = engine.score(ComplexityInput(
        "Reconcile the BOQ: apply retention, deduct omissions, add variations, "
        "calculate the current certificate and compare it with the contract sum."
    ))
    assert result.components.math >= 70


def test_quality_gate_and_candidate_ranking_and_fallback():
    store = BenchmarkEvidenceStore.load()
    candidates, _ = DynamicModelScorer(policy, store).rank(
        category="estimating_qs",
        difficulty="hard",
        complexity_score=70,
        modality=Modality.TEXT,
    )
    eligible = [candidate for candidate in candidates if candidate.eligible]
    rejected = {candidate.model: candidate.rejection_reason for candidate in candidates if not candidate.eligible}
    assert len(eligible) >= 2
    assert eligible[0].score >= eligible[1].score
    assert eligible[0].model != eligible[1].model
    assert rejected["ctc-qwen-flash"].startswith("quality_gate:")


def test_sparse_cell_falls_back_to_category_evidence():
    store = BenchmarkEvidenceStore.load()
    evidence = store.evidence_for(
        model="ctc-openai",
        category="estimating_qs",
        difficulty="hard",
        policy=policy,
    )
    assert evidence is not None
    assert evidence.basis == "category"
    assert evidence.sample_size == 5


def test_missing_benchmark_data_rejects_candidate_without_crashing():
    store = BenchmarkEvidenceStore.load()
    for scope in store.index.values():
        for key in [key for key in scope if key[-1] == "ctc-openai"]:
            del scope[key]
    candidates, _ = DynamicModelScorer(policy, store).rank(
        category="general",
        difficulty="easy",
        complexity_score=10,
        modality=Modality.TEXT,
    )
    candidate = next(item for item in candidates if item.model == "ctc-openai")
    assert candidate.eligible is False
    assert candidate.rejection_reason == "missing_benchmark_evidence"


def test_unsupported_model_is_not_returned_as_evidence():
    store = BenchmarkEvidenceStore.load()
    assert store.evidence_for(
        model="not-configured",
        category="general",
        difficulty="easy",
        policy=policy,
    ) is None


def test_service_selects_next_best_eligible_fallback():
    service = RoutingService(Settings(intelligent_routing_enabled=True))
    decision = service.decide("Compare the options and recommend the best approach.")
    eligible = [item for item in decision.candidates if item["eligible"]]
    assert decision.selected_model == eligible[0]["model"]
    assert decision.fallback_model == eligible[1]["model"]


def test_image_analysis_only_uses_vision_capable_models():
    service = RoutingService(Settings(intelligent_routing_enabled=True))
    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": "Inspect this drawing."},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ],
    }]
    decision = service.decide("Inspect this drawing.", messages=messages)
    assert decision.modality == Modality.IMAGE_ANALYSIS
    assert {item["model"] for item in decision.candidates} == {
        "ctc-gemini", "ctc-qwen-balanced"
    }


def test_image_generation_is_rejected_in_strict_mode():
    service = RoutingService(Settings(intelligent_routing_enabled=True, image_prompts_in_chat="reject"))
    with pytest.raises(ImageGenerationRequiresImageEndpoint):
        service.decide("Generate an image of a modern villa")


def test_image_prompt_in_chat_routes_as_text_by_default_with_guard_metadata():
    """Open WebUI generates the image first and then continues the chat; the
    follow-up completion (and history-embedding background tasks) must not fail."""
    service = RoutingService(Settings(intelligent_routing_enabled=True))
    decision = service.decide("Generate an image of a modern villa")
    assert decision.modality == Modality.TEXT
    assert decision.modality_guard == "image_prompt_routed_as_text"
    assert decision.selected_model
    plain = service.decide("What is concrete?")
    assert plain.modality_guard is None


def test_feature_flag_preserves_legacy_routing():
    service = RoutingService(Settings(
        intelligent_routing_enabled=False,
        small_model="legacy-small",
        strong_model="legacy-strong",
    ))
    decision = service.decide("What is concrete?")
    assert decision.selected_model == "legacy-small"
    assert decision.intelligent_routing is False


def test_invalid_quality_gate_is_rejected():
    invalid = copy.deepcopy(policy)
    object.__setattr__(invalid, "quality_gate", 11)
    with pytest.raises(ValueError):
        invalid.validate()
