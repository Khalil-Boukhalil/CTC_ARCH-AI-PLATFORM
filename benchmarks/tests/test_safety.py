import json

import pytest

from benchmarks.runner.litellm_client import LiteLLMClient, TransportResponse
from benchmarks.runner.models import redact_secrets
from benchmarks.runner.run_benchmark import (
    DEFAULT_DATASET, budget_allows, build_completion_payload, estimated_request_cost, load_completed,
    load_spend_or_reservations,
)
from benchmarks.runner.models import BenchmarkCase, ModelDefinition


class FakeTransport:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = 0

    def request(self, method, path, payload):
        self.calls += 1
        return next(self.responses)


def test_failed_api_request_is_recordable_and_retries_are_bounded():
    transport = FakeTransport([
        TransportResponse(503, {}, {"error": {"message": "temporary"}}),
        TransportResponse(400, {}, {"error": {"message": "bad request"}}),
    ])
    result = LiteLLMClient(transport, max_retries=2).complete({"model": "x", "messages": []})
    assert result.status_code == 400
    assert result.retries == 1
    assert transport.calls == 2
    assert result.error == "bad request"


def test_resume_recognizes_only_terminal_pairs(tmp_path):
    path = tmp_path / "results.jsonl"
    path.write_text(
        json.dumps({"benchmark_id": "QS-01", "model_alias": "a", "status": "SUCCESS"}) + "\n"
        + json.dumps({"benchmark_id": "QS-02", "model_alias": "a", "status": "RUNNING"}) + "\n",
        encoding="utf-8",
    )
    assert load_completed(path) == {("QS-01", "a")}


def test_resume_restores_consumed_budget(tmp_path):
    path = tmp_path / "results.jsonl"
    path.write_text(
        json.dumps({"benchmark_id":"QS-01","model_alias":"a","status":"SUCCESS",
                    "cost_usd":0.02,"estimated_max_cost_usd":0.03,"retries":1}) + "\n"
        + json.dumps({"benchmark_id":"QS-02","model_alias":"a","status":"FAILED",
                      "cost_usd":None,"estimated_max_cost_usd":0.04,"retries":0}) + "\n",
        encoding="utf-8",
    )
    assert load_spend_or_reservations(path) == 0.09


def test_budget_estimate_is_conservative_and_unknown_price_is_none():
    case = BenchmarkCase("QS-01", "estimating_qs", "easy", "12345678", {}, (), (), (), True, max_output_tokens=10)
    priced = ModelDefinition("a", input_cost_per_token=0.01, output_cost_per_token=0.02)
    assert estimated_request_cost(case, priced) is not None
    assert estimated_request_cost(case, ModelDefinition("b")) is None
    assert budget_allows(0.5, 0.4, 1.0)
    assert not budget_allows(0.7, 0.4, 1.0)
    assert not budget_allows(0, None, 1.0)


def test_secret_redaction_is_recursive():
    value = {
        "authorization": "Bearer top-secret",
        "nested": {"api_key": "top-secret", "message": "master_key=top-secret"},
        "total_tokens": 123,
    }
    rendered = json.dumps(redact_secrets(value))
    assert "top-secret" not in rendered
    assert rendered.count("[REDACTED]") == 3
    assert redact_secrets(value)["total_tokens"] == 123


@pytest.mark.parametrize("alias", ["ctc-openai", "ctc-openai-sol"])
def test_openai_default_temperature_models_omit_temperature_but_record_adjustment(alias):
    case = BenchmarkCase("QS-01", "estimating_qs", "easy", "calculate", {}, (), (), (), True)
    benchmark = json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))
    payload, requested, adjustments = build_completion_payload(
        case, ModelDefinition(alias), benchmark
    )
    assert "temperature" not in payload
    assert payload["max_tokens"] == 800
    assert requested == {"temperature": 0, "max_tokens": 800}
    assert adjustments["temperature"]["action"] == "omitted"
    assert adjustments["temperature"]["requested_value"] == 0
    assert "provider-default temperature" in adjustments["temperature"]["reason"]


def test_models_without_override_keep_common_temperature():
    case = BenchmarkCase("QS-01", "estimating_qs", "easy", "calculate", {}, (), (), (), True)
    benchmark = {
        "settings": {"temperature": 0},
        "model_parameter_compatibility": {
            "ctc-openai": {"omit": {"temperature": "provider default only"}}
        },
    }
    payload, requested, adjustments = build_completion_payload(
        case, ModelDefinition("ctc-qwen-flash"), benchmark
    )
    assert payload["temperature"] == 0
    assert requested["temperature"] == 0
    assert adjustments == {}


def test_completion_result_records_only_actual_transmitted_settings():
    transport = FakeTransport([
        TransportResponse(200, {}, {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })
    ])
    result = LiteLLMClient(transport).complete({
        "model": "ctc-openai", "messages": [], "max_tokens": 800,
    })
    assert result.settings == {"max_tokens": 800}
    assert "temperature" not in result.settings
