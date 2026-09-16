import pytest

from benchmarks.runner.models import BenchmarkCase
from benchmarks.scoring.evaluator import evaluate
from benchmarks.scoring.code_sandbox import run_python_function_tests
from benchmarks.scoring.model_score import ScoreWeights, calculate_model_score, penalty_from_efficiency_score
from benchmarks.scoring.normalization import normalize_cost, normalize_latency


def test_deterministic_numeric_scoring():
    case = BenchmarkCase(
        "QS-00", "estimating_qs", "easy", "", {}, (), (), (), True,
        evaluation={"json": True, "numeric_tolerance": 0.01, "exact_paths": {"total": 98.5}},
    )
    response = {"choices": [{"message": {"content": "{\"total\":98.5}"}}]}
    result = evaluate(case, response)
    assert result.deterministic_score == 10
    assert result.passed_checks == result.total_checks


def test_normalization_anchors_and_clamping():
    assert normalize_latency(1000, 1000, 30000) == 10
    assert normalize_latency(30000, 1000, 30000) == 0
    assert normalize_cost(1, 0, 0.25) == 0
    with pytest.raises(ValueError):
        normalize_cost(1, 2, 1)


def test_model_score_uses_penalty_inputs():
    weights = ScoreWeights(0.3, 0.3, 0.2, 0.1, 0.1)
    score = calculate_model_score(
        quality=8, reliability=9, suitability=7,
        normalized_cost=penalty_from_efficiency_score(8),
        normalized_latency=penalty_from_efficiency_score(6), weights=weights,
    )
    assert score == 5.9


def test_code_function_tests_run_in_sandbox():
    result = run_python_function_tests(
        "def subtotal(items):\n    return sum(items)\n",
        {"function": "subtotal", "cases": [{"args": [[1, 2]], "expected": 3}]},
    )
    assert result.error is None
    assert result.checks == [{
        "check": "python_function_case:0", "passed": True,
        "actual": 3, "raised": None,
    }]
