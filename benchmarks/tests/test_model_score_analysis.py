import pytest

from benchmarks.analysis.model_score_analysis import (
    QUALITY_GATE,
    aggregate_metrics,
    analyze,
    choose_cell_basis,
    load_canonical_results,
    passes_quality_gate,
    quality_observation,
    select_primary_fallback,
)
from benchmarks.scoring.model_score import calculate_efficiency_model_score
from benchmarks.scoring.normalization import robust_relative_efficiency


def result_row(*, status="SUCCESS", score=10.0, manual=False, human=None):
    return {
        "status": status,
        "latency_ms": 1000 if status == "SUCCESS" else 500,
        "cost_usd": 0.01 if status == "SUCCESS" else None,
        "input_tokens": 10,
        "output_tokens": 20,
        "total_tokens": 30,
        "evaluation": {
            "deterministic_score": score,
            "manual_review_required": manual,
            "human_score": human,
            "llm_judge_score": 9.9,
        } if status == "SUCCESS" else None,
    }


def test_robust_relative_normalization_limits_extreme_influence():
    scores = robust_relative_efficiency({"a": 1.0, "b": 2.0, "c": 3.0, "outlier": 1_000_000.0})
    assert scores["a"] == 10.0
    assert scores["outlier"] == 0.0
    assert scores["b"] > scores["c"] > scores["outlier"]
    assert scores["b"] > 0.0  # The outlier does not collapse every other model to zero.


def test_efficiency_model_score_uses_requested_positive_weights():
    assert calculate_efficiency_model_score(
        quality=8, reliability=10, suitability=9,
        cost_efficiency=7, latency_efficiency=6,
    ) == pytest.approx(8.3)


def test_quality_gate_is_inclusive_at_eight():
    assert not passes_quality_gate(7.9999)
    assert passes_quality_gate(QUALITY_GATE)
    assert passes_quality_gate(9.0)
    assert not passes_quality_gate(None)


def test_failed_requests_reduce_reliability_without_receiving_quality():
    metrics = aggregate_metrics([result_row(), result_row(status="FAILED")])
    assert metrics["successful"] == 1
    assert metrics["failed"] == 1
    assert metrics["reliability"] == 5.0
    assert metrics["quality"] == 10.0
    assert metrics["quality_scored_n"] == 1


def test_missing_manual_score_is_not_replaced_by_deterministic_or_llm_judge():
    row = result_row(score=10.0, manual=True, human=None)
    assert quality_observation(row) == ("manual_pending", None)
    metrics = aggregate_metrics([row])
    assert metrics["quality"] is None
    assert metrics["quality_scored_n"] == 0
    assert metrics["manual_review_pending_n"] == 1


def test_explicit_human_score_can_score_manual_case():
    row = result_row(score=10.0, manual=True, human=7.5)
    assert quality_observation(row) == ("human", 7.5)
    assert aggregate_metrics([row])["quality"] == 7.5


def test_primary_and_fallback_are_quality_gated_then_score_ranked():
    primary, fallback = select_primary_fallback([
        {"model_alias": "cheap-low-quality", "quality": 7.9, "model_score": 9.9},
        {"model_alias": "eligible-b", "quality": 8.5, "model_score": 8.6},
        {"model_alias": "eligible-a", "quality": 9.0, "model_score": 9.1},
    ])
    assert primary["model_alias"] == "eligible-a"
    assert fallback["model_alias"] == "eligible-b"


def test_sparse_cell_handling_uses_fallback_or_defers_manual_cells():
    assert choose_cell_basis(
        direct_scored_n=2, benchmark_case_n=2, manual_pending_n=0,
    ) == ("category_difficulty", "low")
    assert choose_cell_basis(
        direct_scored_n=1, benchmark_case_n=1, manual_pending_n=0,
    ) == ("category_fallback", "very_low")
    assert choose_cell_basis(
        direct_scored_n=0, benchmark_case_n=1, manual_pending_n=1,
    ) == ("pending_human_review", "none")
    assert choose_cell_basis(
        direct_scored_n=0, benchmark_case_n=0, manual_pending_n=0,
    ) == ("category_fallback_unobserved", "very_low")


def test_completed_results_have_unique_full_canonical_coverage():
    canonical, exclusions, metadata = load_canonical_results()
    assert len(canonical) == 400
    assert len(exclusions) == 50
    assert len(metadata["models"]) == 8
    assert all(row["model_alias"] == "ctc-openai-sol" for row in exclusions)
    assert all("temperature" in row["error"].lower() for row in exclusions)


def test_analysis_generates_expected_machine_readable_outputs(tmp_path):
    result = analyze(output_dir=tmp_path)
    assert len(result["overall"]) == 8
    assert len(result["by_category"]) == 80
    assert len(result["by_difficulty"]) == 32
    assert len(result["by_cell"]) == 320
    assert len(result["routing_matrix"]) == 40
    assert len(result["manual_rows"]) == 48
    assert len(result["exclusions"]) == 50
    for name in (
        "model_score_overall.csv",
        "model_score_by_category.csv",
        "model_score_by_difficulty.csv",
        "model_score_by_category_difficulty.csv",
        "model_score_routing_matrix.csv",
        "model_score_report.md",
    ):
        assert (tmp_path / name).is_file()
