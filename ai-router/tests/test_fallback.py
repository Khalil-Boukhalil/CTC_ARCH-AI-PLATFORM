import json

import httpx
import pytest

from router.config import Settings
from router.executor import LiteLLMExecutor
from router.models import RoutingDecision, TaskCategory
from router.response_metadata import add_model_metadata


@pytest.mark.asyncio
async def test_failed_primary_model_falls_back_once():
    attempted_models = []

    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        attempted_models.append(payload["model"])
        if payload["model"] == "ctc-qwen-strong":
            return httpx.Response(503, json={"error": "model unavailable"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    executor = LiteLLMExecutor(Settings(), client=client)
    decision = RoutingDecision(
        category=TaskCategory.CODING,
        selected_model="ctc-qwen-strong",
        fallback_model="ctc-qwen-small",
        reason="test",
    )

    result = await executor.execute(
        payload={"model": "ctc-arch-auto", "messages": [], "stream": False},
        incoming_headers={"authorization": "Bearer test"},
        decision=decision,
        request_id="fallback-test",
    )

    assert result.fallback_used is True
    assert result.final_model == "ctc-qwen-small"
    assert attempted_models == ["ctc-qwen-strong", "ctc-qwen-small"]
    annotated = json.loads(
        add_model_metadata(
            result.response.content,
            Settings().model_display_name(result.final_model),
        )
    )
    assert annotated["model"] == "Qwen Small"
    await client.aclose()
