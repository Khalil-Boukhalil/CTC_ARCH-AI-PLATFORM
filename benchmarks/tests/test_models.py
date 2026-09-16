from pathlib import Path

from benchmarks.runner.models import BenchmarkCase, ModelDefinition, discover_models_from_litellm_config, eligible_pairs


ROOT = Path(__file__).resolve().parents[2]


def case(modality="text"):
    return BenchmarkCase("TST-01", "test", "easy", "p", {}, (), (), (), True, modality)


def test_models_are_discovered_from_repository_config():
    models = discover_models_from_litellm_config(ROOT / "litellm" / "config.yaml")
    aliases = [model.alias for model in models]
    assert aliases
    assert len(aliases) == len(set(aliases))
    assert all(model.provider_model for model in models)


def test_iteration_is_case_then_every_model():
    cases = [case(), BenchmarkCase("TST-02", "test", "easy", "p", {}, (), (), (), True)]
    models = [ModelDefinition("a"), ModelDefinition("b")]
    pairs = eligible_pairs(cases, models)
    assert [(item.id, model.alias) for item, model, _ in pairs] == [
        ("TST-01", "a"), ("TST-01", "b"), ("TST-02", "a"), ("TST-02", "b")
    ]


def test_unsupported_modality_is_skipped_not_failed():
    pairs = eligible_pairs([case("vision")], [ModelDefinition("text-only")])
    assert pairs[0][2] == "SKIPPED_UNSUPPORTED"
