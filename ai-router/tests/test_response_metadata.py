import json

import pytest

from router.config import Settings
from router.response_metadata import add_model_metadata, add_model_metadata_to_sse


def test_success_response_uses_safe_display_name():
    settings = Settings(model_display_names={"ctc-openai": "GPT-5.6 Luna"})
    body = json.dumps(
        {
            "id": "chatcmpl-test",
            "model": "provider-internal-model",
            "choices": [{"message": {"role": "assistant", "content": "Hello"}}],
        }
    ).encode()

    result = json.loads(
        add_model_metadata(body, settings.model_display_name("ctc-openai"))
    )

    assert result["model"] == "GPT-5.6 Luna"
    assert result["choices"][0]["message"]["content"] == "Hello"
    assert "ctc-openai" not in json.dumps(result)
    assert "provider-internal-model" not in json.dumps(result)


@pytest.mark.parametrize(
    ("alias", "display"),
    [("ctc-openai", "GPT-5.6 Luna"), ("ctc-openai-sol", "GPT-5.6 Sol")],
)
def test_normal_chat_attribution_tracks_final_router_model(alias, display):
    settings = Settings()
    result = json.loads(add_model_metadata(b'{"choices":[]}', settings.model_display_name(alias)))
    assert result["model"] == display


def test_unknown_alias_is_not_exposed():
    settings = Settings(model_display_names={})
    body = b'{"choices":[{"message":{"content":"Hello"}}]}'

    assert add_model_metadata(body, settings.model_display_name("secret-alias")) == body


def test_error_response_has_no_model_metadata():
    body = b'{"error":{"message":"upstream failed"}}'

    result = json.loads(add_model_metadata(body, "GPT-5.6 Luna"))

    assert "model" not in result


@pytest.mark.asyncio
async def test_streaming_metadata_survives_split_chunks_and_done_marker():
    async def chunks():
        yield b'data: {"id":"1","choices":[{"delta":{"content":"Hel'
        yield b'lo"}}]}\n\ndata: {"id":"1","choices":[{"delta":{},"finish_reason":"stop"}]}'
        yield b'\n\ndata: [DONE]\n\n'

    output = b"".join(
        [chunk async for chunk in add_model_metadata_to_sse(chunks(), "GPT-5.6 Luna")]
    )
    events = [event for event in output.decode().split("\n\n") if event]
    first = json.loads(events[0][len("data: ") :])
    second = json.loads(events[1][len("data: ") :])

    assert first["model"] == "GPT-5.6 Luna"
    assert first["choices"][0]["delta"]["content"] == "Hello"
    assert second["model"] == "GPT-5.6 Luna"
    assert events[2] == "data: [DONE]"


@pytest.mark.asyncio
async def test_streaming_error_event_has_no_model_metadata():
    async def chunks():
        yield b'data: {"error":{"message":"stream failed"}}\n\n'

    output = b"".join(
        [chunk async for chunk in add_model_metadata_to_sse(chunks(), "GPT-5.6 Luna")]
    )

    assert json.loads(output.decode()[len("data: ") :])["error"]
    assert b'"model"' not in output


def test_display_name_mapping_can_be_extended(monkeypatch):
    monkeypatch.setenv(
        "MODEL_DISPLAY_NAMES_JSON",
        json.dumps({"ctc-claude": "Claude Sonnet", "ctc-qwen": "Qwen Plus"}),
    )

    settings = Settings.from_environment()

    assert settings.model_display_name("ctc-claude") == "Claude Sonnet"
    assert settings.model_display_name("ctc-qwen") == "Qwen Plus"
    assert settings.model_display_name("unmapped-provider") is None
