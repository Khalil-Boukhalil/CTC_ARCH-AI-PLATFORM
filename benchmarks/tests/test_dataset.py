from pathlib import Path

from benchmarks.runner.models import load_benchmark, validate_benchmark


ROOT = Path(__file__).resolve().parents[1]


def test_fixed_dataset_is_valid_and_balanced():
    raw, cases = load_benchmark(ROOT / "benchmark.json")
    assert validate_benchmark(raw, ROOT) == []
    assert len(cases) == 50
    counts = {category: sum(case.category == category for case in cases) for category in raw["categories"]}
    assert set(counts.values()) == {5}
    assert len({case.id for case in cases}) == 50


def test_dataset_is_synthetic_and_has_no_absolute_inputs():
    raw, cases = load_benchmark(ROOT / "benchmark.json")
    assert "synthetic" in raw["description"].lower()
    assert all(not Path(item).is_absolute() for case in cases for item in case.input_files)
