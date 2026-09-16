"""Router V2 tests: complexity engine V2, policy flags, scoring rules, metadata."""
import copy
import json
from pathlib import Path

import httpx
import pytest

from router.complexity import ComplexityInput
from router.complexity_v2 import COMPONENT_NAMES_V2, ComplexityEngineV2
from router.config import Settings
from router.decision_logging import log_decision
from router.executor import LiteLLMExecutor
from router.model_scoring import BenchmarkEvidenceStore, DynamicModelScorer, dominates
from router.models import Modality, RoutingDecision, TaskCategory
from router.policy import DEFAULT_POLICY_PATH, DEFAULT_POLICY_PATH_V2, RouterPolicy
from router.response_metadata import add_model_metadata
from router.service import ImageGenerationRequiresImageEndpoint, RoutingService
from router.task_classifier import classify_task


policy_v1 = RouterPolicy.load(DEFAULT_POLICY_PATH)
policy_v2 = RouterPolicy.load(DEFAULT_POLICY_PATH_V2)
engine_v2 = ComplexityEngineV2(policy_v2)
BENCHMARK = json.loads(
    (Path(__file__).resolve().parents[2] / "benchmarks" / "benchmark.json").read_text(encoding="utf-8")
)


def v2_service(**overrides) -> RoutingService:
    return RoutingService(Settings(
        intelligent_routing_enabled=True, intelligent_routing_version="v2", **overrides
    ))


# ----------------------------------------------------------------- policy / flag
def test_v1_policy_is_unchanged_by_v2_loader():
    assert policy_v1.complexity_engine == "v1"
    assert policy_v1.aggregation_exponent == 1.0
    assert policy_v1.dominance_enabled is False
    assert policy_v1.vision_eligibility == "declared"
    assert set(policy_v1.complexity_weights) == {"reasoning", "constraints", "tokens", "files", "math", "task_depth"}
    assert policy_v1.dynamic_weights.base["cost"] == 0.20


def test_v2_policy_declares_eight_components_summing_to_one():
    assert policy_v2.complexity_engine == "v2"
    assert set(policy_v2.complexity_weights) == set(COMPONENT_NAMES_V2)
    assert sum(policy_v2.complexity_weights.values()) == pytest.approx(1.0)
    assert all(value >= 0 for value in policy_v2.complexity_weights.values())


def test_version_flag_selects_engine_and_policy(monkeypatch):
    monkeypatch.setenv("INTELLIGENT_ROUTING_VERSION", "v2")
    assert Settings.from_environment().intelligent_routing_version == "v2"
    monkeypatch.setenv("INTELLIGENT_ROUTING_VERSION", "v1")
    assert Settings.from_environment().intelligent_routing_version == "v1"
    monkeypatch.delenv("INTELLIGENT_ROUTING_VERSION")
    assert Settings.from_environment().intelligent_routing_version == "v1"
    monkeypatch.setenv("INTELLIGENT_ROUTING_VERSION", "v9")
    with pytest.raises(ValueError):
        Settings.from_environment()


def test_v1_service_still_uses_six_component_engine():
    service = RoutingService(Settings(intelligent_routing_enabled=True))
    decision = service.decide("Compare the options and recommend the best approach.")
    assert decision.router_version == "v1"
    assert set(decision.complexity["components"]) == {"reasoning", "constraints", "tokens", "files", "math", "task_depth"}
    assert decision.policy_version == "ctc-arch-intelligent-router-v1"


def test_v2_service_uses_eight_component_engine():
    decision = v2_service().decide("Compare the options and recommend the best approach.")
    assert decision.router_version == "v2"
    assert decision.complexity["engine"] == "v2"
    assert set(decision.complexity["components"]) == set(COMPONENT_NAMES_V2)
    assert decision.policy_version == "ctc-arch-intelligent-router-v2"
    assert decision.score_margin is not None and decision.score_margin >= 0


# ----------------------------------------------------------------- complexity V2
def test_v2_components_and_score_are_bounded():
    result = engine_v2.score(ComplexityInput(
        "Analyze, optimize, reconcile, calculate and explain every dependency; must, cannot, exactly one, "
        "minimize, retention, certificate, tender, do not claim compliance. Return JSON only with a_b, c_d, e_f.",
        input_files=("a.csv", "b.xlsx", "c.pdf", "d.png"),
        approximate_file_bytes=4_000_000,
    ))
    assert 0 <= result.final_score <= 100
    assert all(0 <= value <= 100 for value in result.components.values())
    assert result.difficulty in {"easy", "medium", "hard", "critical"}


def test_v2_is_deterministic():
    item = ComplexityInput("Allocate crews Alpha and Beta; P must occur Monday; minimize finish day.")
    first = engine_v2.score(item)
    second = engine_v2.score(item)
    assert first.as_dict() == second.as_dict()


def test_v2_thresholds_are_monotonic_and_applied():
    thresholds = policy_v2.active_thresholds
    assert thresholds.easy_max < thresholds.medium_max < thresholds.hard_max
    assert thresholds.difficulty(thresholds.easy_max) == "easy"
    assert thresholds.difficulty(thresholds.easy_max + 0.01) == "medium"
    assert thresholds.difficulty(thresholds.hard_max + 0.01) == "critical"


def test_v2_token_volume_alone_does_not_make_critical():
    result = engine_v2.score(ComplexityInput("Summarize this document: " + "word " * 5000))
    assert result.components["context"] > 60
    assert result.difficulty != "critical"


def test_v2_image_bytes_are_not_tokens():
    small = engine_v2.score(ComplexityInput("Read the chart image. Return JSON only with total_m3.", input_files=("a.png",), approximate_file_bytes=20_000))
    large = engine_v2.score(ComplexityInput("Read the chart image. Return JSON only with total_m3.", input_files=("a.png",), approximate_file_bytes=9_000_000))
    assert small.estimated_tokens == large.estimated_tokens


def test_v2_short_logic_puzzle_is_hard_or_critical():
    result = engine_v2.score(ComplexityInput(
        "Exactly one statement is true: (1) Bid A is lowest. (2) Bid B is lowest. (3) Bid A is not lowest. "
        "Assume exactly one bid is lowest. Return JSON only with lowest_bid and true_statement_number."
    ))
    assert result.estimated_tokens < 100
    assert result.difficulty in {"hard", "critical"}
    assert result.components["reasoning"] > result.components["computation"]


def test_v2_consequence_signal_separates_tender_clarification_from_simple_rewrite():
    simple = engine_v2.score(ComplexityInput("Rewrite professionally and concisely: 'Send the drawings fast.' Do not add dates."))
    tender = engine_v2.score(ComplexityInput(
        "Draft a one-paragraph tender clarification stating that quantities are provisional and bidders must price "
        "consistently. Do not introduce contractual or legal conclusions."
    ))
    assert tender.components["risk"] > simple.components["risk"]
    assert tender.final_score > simple.final_score


def test_v2_computation_measures_chain_depth_not_number_count():
    many_numbers = engine_v2.score(ComplexityInput("Values: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12. Return JSON only with echo."))
    chained = engine_v2.score(ComplexityInput(
        "Original contract USD 820,000; additions 46,500; omissions 18,200. Work completed 63%. Retention 10%. "
        "Previous certificates USD 410,000. Return JSON only with adjusted_contract, retention, net_to_date, current_certificate."
    ))
    assert chained.components["computation"] > many_numbers.components["computation"]


def test_v2_document_context_numbers_do_not_inflate_computation():
    prompt = "Read the attached report. Return JSON only with crew_count."
    plain = engine_v2.score(ComplexityInput(prompt, input_files=("r.txt",)))
    numeric_context = engine_v2.score(ComplexityInput(prompt, context_text="12 45 78 90 12% 34% USD 1,000 " * 50, input_files=("r.txt",)))
    assert numeric_context.components["computation"] == plain.components["computation"]


def test_v2_signals_are_exposed_for_explanation():
    result = engine_v2.score(ComplexityInput("Prioritize tasks; urgent items first, then items due today. Return JSON only as {\"ordered_ids\":[]}"))
    payload = result.as_dict()
    assert set(payload["signals"]) == set(COMPONENT_NAMES_V2)
    assert payload["aggregation_exponent"] == 1.0


# ----------------------------------------------------------------- category preservation
def test_category_classifier_accuracy_on_benchmark_is_preserved():
    hits = 0
    for case in BENCHMARK["cases"]:
        modality = Modality.IMAGE_ANALYSIS if case["category"] == "vision" else Modality.TEXT
        files = tuple(Path(name).name for name in case.get("input_files", []))
        predicted = classify_task(case["prompt"], modality=modality, input_files=files).category.value
        hits += predicted == case["category"]
    assert hits / len(BENCHMARK["cases"]) >= 0.96


# ----------------------------------------------------------------- scoring rules
@pytest.mark.parametrize("score", [0, 1, 25, 50, 75, 99, 100])
def test_v2_dynamic_weights_are_non_negative_and_sum_to_one(score):
    weights = policy_v2.dynamic_weights.at(score)
    assert all(value >= 0 for value in weights.values())
    assert sum(weights.values()) == pytest.approx(1.0)


def test_v2_latency_parity_at_low_complexity():
    weights = policy_v2.dynamic_weights.at(0)
    assert weights["latency"] == pytest.approx(weights["cost"])
    assert policy_v2.dynamic_weights.at(100)["latency"] == pytest.approx(0.0)


def test_quality_gate_rejections_are_visible_with_reason():
    store = BenchmarkEvidenceStore.load()
    candidates, _ = DynamicModelScorer(policy_v2, store).rank(
        category="estimating_qs", difficulty="hard", complexity_score=70, modality=Modality.TEXT,
    )
    rejected = {c.model: c.rejection_reason for c in candidates if not c.eligible}
    assert rejected["ctc-qwen-flash"].startswith("quality_gate:")
    eligible = [c for c in candidates if c.eligible]
    assert eligible[0].score >= eligible[1].score
    assert all(abs(sum(c.score_breakdown.values()) - c.score) < 1e-3 for c in eligible if c.specialist_override is None)


def test_evidence_hierarchy_falls_back_by_sample_size():
    store = BenchmarkEvidenceStore.load()
    sparse = store.evidence_for(model="ctc-openai", category="estimating_qs", difficulty="hard", policy=policy_v2)
    assert sparse is not None and sparse.basis == "category"
    unscored_category = store.evidence_for(model="ctc-openai", category="professional_writing", difficulty="medium", policy=policy_v2)
    assert unscored_category is not None and unscored_category.basis == "difficulty"
    assert unscored_category.confidence in {"medium", "high"}


def test_missing_evidence_rejects_without_crashing():
    store = BenchmarkEvidenceStore.load()
    for scope in store.index.values():
        for key in [key for key in scope if key[-1] == "ctc-openai"]:
            del scope[key]
    candidates, _ = DynamicModelScorer(policy_v2, store).rank(
        category="general", difficulty="easy", complexity_score=10, modality=Modality.TEXT,
    )
    candidate = next(item for item in candidates if item.model == "ctc-openai")
    assert candidate.eligible is False and candidate.rejection_reason == "missing_benchmark_evidence"


def test_efficiency_normalization_is_relative_and_bounded():
    store = BenchmarkEvidenceStore.load()
    for row in store.artifact["scopes"]["category"]:
        for metric in ("cost_efficiency", "latency_efficiency"):
            if row[metric] is not None:
                assert 0 <= row[metric] <= 10
    overall = {row["model"]: row for row in store.artifact["scopes"]["overall"]}
    assert overall["ctc-openai"]["latency_efficiency"] == 10
    assert overall["ctc-qwen-balanced"]["latency_efficiency"] == 0
    assert overall["ctc-qwen-flash"]["cost_efficiency"] == 10


def test_pareto_dominance_helper():
    strong = {"quality": 9.5, "reliability": 10, "suitability": 9.5, "cost_efficiency": 9.7, "latency_efficiency": 10}
    weak = {"quality": 8.9, "reliability": 10, "suitability": 8.9, "cost_efficiency": 3.7, "latency_efficiency": 0}
    assert dominates(strong, weak)
    assert not dominates(weak, strong)
    assert not dominates(strong, strong)


def test_dominance_tiering_is_configurable_and_off_by_default():
    assert policy_v2.dominance_enabled is False
    store = BenchmarkEvidenceStore.load()
    enabled = copy.deepcopy(policy_v2)
    object.__setattr__(enabled, "dominance_enabled", True)
    candidates, _ = DynamicModelScorer(enabled, store).rank(
        category="excel_data", difficulty="medium", complexity_score=20, modality=Modality.TEXT,
    )
    eligible = [c for c in candidates if c.eligible]
    assert eligible[0].dominated_by is None
    assert any(c.dominated_by for c in eligible)
    assert all(c.dominated_by is None for c in eligible[: [bool(c.dominated_by) for c in eligible].index(True)])


# ----------------------------------------------------------------- Qwen Balanced behaviour
def test_qwen_balanced_is_never_primary_in_v2_simulation_of_text_categories():
    service = v2_service()
    for category in ("general", "construction", "estimating_qs", "excel_data", "document_analysis", "coding_automation"):
        for difficulty in ("easy", "medium", "hard", "critical"):
            candidates, _ = service.model_scorer.rank(
                category=category, difficulty=difficulty, complexity_score=30, modality=Modality.TEXT,
            )
            eligible = [c for c in candidates if c.eligible]
            assert eligible[0].model != "ctc-qwen-balanced"


def test_vision_pool_uses_benchmark_evidenced_capability_in_v2():
    service = v2_service()
    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": "Read the chart image. Return JSON only with total_m3."},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ],
    }]
    decision = service.decide("Read the chart image.", messages=messages)
    assert decision.modality == Modality.IMAGE_ANALYSIS
    sources = {c["model"]: c["eligibility_source"] for c in decision.candidates}
    assert sources["ctc-gemini"] == "declared"
    assert sources["ctc-qwen-balanced"] == "declared"
    assert sources["ctc-openai"] == "evidenced"
    assert decision.selected_model == "ctc-openai"
    assert decision.selected_model != "ctc-qwen-balanced"


def test_vision_pool_stays_declared_only_under_v1():
    service = RoutingService(Settings(intelligent_routing_enabled=True))
    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": "Inspect this drawing."},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ],
    }]
    decision = service.decide("Inspect this drawing.", messages=messages)
    assert {c["model"] for c in decision.candidates} == {"ctc-gemini", "ctc-qwen-balanced"}


def test_evidenced_vision_requires_successful_scored_observations():
    store = BenchmarkEvidenceStore.load()
    assert store.vision_evidenced("ctc-openai", 3)
    assert not store.vision_evidenced("ctc-openai", 6)
    row = store.index["category"][("vision", "ctc-openai-sol")]
    row["successful"] = row["attempted"] - 1
    assert not store.vision_evidenced("ctc-openai-sol", 3)


# ----------------------------------------------------------------- routes, fallback, attribution
def test_image_generation_stays_isolated_from_v2_engine():
    with pytest.raises(ImageGenerationRequiresImageEndpoint):
        v2_service(image_prompts_in_chat="reject").decide("Generate an image of a modern villa")
    routed = v2_service().decide("Generate an image of a modern villa")
    assert routed.modality_guard == "image_prompt_routed_as_text"


def test_v2_next_best_fallback_and_margin():
    decision = v2_service().decide("Compare the options and recommend the best approach.")
    eligible = [item for item in decision.candidates if item["eligible"]]
    assert decision.selected_model == eligible[0]["model"]
    assert decision.fallback_model == eligible[1]["model"]
    assert decision.score_margin == pytest.approx(eligible[0]["score"] - eligible[1]["score"], abs=1e-3)


@pytest.mark.asyncio
async def test_fallback_attribution_shows_actual_model_under_v2():
    attempted = []

    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        attempted.append(payload["model"])
        if payload["model"] == "ctc-openai":
            return httpx.Response(503, json={"error": "unavailable"})
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}], "model": "provider/x"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = Settings(intelligent_routing_enabled=True, intelligent_routing_version="v2")
    decision = RoutingService(settings).decide("Concrete works USD 42,500; contingency 7%. Return JSON only with final_total.")
    assert decision.selected_model == "ctc-openai"
    result = await LiteLLMExecutor(settings, client=client).execute(
        payload={"model": "ctc-arch-auto", "messages": [], "stream": False},
        incoming_headers={"authorization": "Bearer test"}, decision=decision, request_id="v2-fallback",
    )
    assert result.fallback_used is True
    assert result.final_model == decision.fallback_model
    annotated = json.loads(add_model_metadata(result.response.content, settings.model_display_name(result.final_model)))
    assert annotated["model"] == settings.model_display_name(decision.fallback_model)
    assert attempted == ["ctc-openai", decision.fallback_model]
    await client.aclose()


def test_decision_log_contains_v2_metadata_and_no_prompt(caplog):
    decision = v2_service().decide("Draft a tender clarification for bidders; do not introduce legal conclusions.")
    with caplog.at_level("INFO", logger="ctc_arch.router"):
        log_decision(
            request_id="req-1", decision=decision, fallback_used=True, final_model=decision.fallback_model,
            success=True, latency_ms=12.5, token_usage={"total_tokens": 10}, cost_usd=0.0001, provider="openai",
        )
    record = json.loads(next(r.getMessage() for r in caplog.records if "routing_decision" in r.getMessage()))
    assert record["router_version"] == "v2" and record["policy_version"] == "ctc-arch-intelligent-router-v2"
    assert record["final_model"] == decision.fallback_model and record["fallback_used"] is True
    assert record["score_margin"] is not None and record["complexity"]["components"]["risk"] > 0
    assert "tender clarification" not in json.dumps(record)


@pytest.mark.asyncio
async def test_routing_preview_reports_v2_fields_without_model_call():
    from types import SimpleNamespace
    from starlette.requests import Request
    from router.main import routing_preview

    body = json.dumps({"prompt": "Reconcile the BOQ, apply retention and compare with the contract sum."}).encode()
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.disconnect"}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    settings = Settings(router_internal_api_key="router-secret-key-xyz", intelligent_routing_enabled=True, intelligent_routing_version="v2")
    app = SimpleNamespace(state=SimpleNamespace(settings=settings, routing_service=RoutingService(settings)))
    request = Request({"type": "http", "method": "POST", "path": "/v1/routing/preview",
                       "headers": [(b"authorization", b"Bearer router-secret-key-xyz"), (b"content-type", b"application/json")], "app": app}, receive)
    response = await routing_preview(request)
    payload = json.loads(response.body)
    assert response.status_code == 200
    assert payload["router_version"] == "v2" and payload["score_margin"] is not None
    assert set(payload["complexity"]["components"]) == set(COMPONENT_NAMES_V2)
    assert all("score_breakdown" in c for c in payload["candidates"])
    assert "router-secret-key-xyz" not in json.dumps(payload)  # no secrets in preview

    unauthorized = Request({"type": "http", "method": "POST", "path": "/v1/routing/preview",
                            "headers": [(b"content-type", b"application/json")], "app": app}, receive)
    assert (await routing_preview(unauthorized)).status_code == 401
