from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_artifact_and_image_aliases_use_the_reviewed_provider_models():
    config = (REPOSITORY_ROOT / "litellm" / "config.yaml").read_text(encoding="utf-8")
    assert "model_name: ctc-claude-opus" in config
    assert "model: openrouter/anthropic/claude-opus-5" in config
    assert "model_name: ctc-openai-image" in config
    assert "model: openai/gpt-image-2.5-sunburst" in config
