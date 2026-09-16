from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = Path(__file__).resolve().parent / "outputs"
TARGET = ROOT.parent / "ai-router" / "router" / "data" / "model_evidence_v1.json"
METRICS = (
    "quality", "reliability", "suitability", "cost_efficiency",
    "latency_efficiency", "quality_scored_n", "attempted", "successful",
)


def _read_csv(name: str) -> list[dict[str, str]]:
    with (OUTPUTS / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _number(value: str) -> float | int | None:
    if value == "" or value is None:
        return None
    number = float(value)
    return int(number) if number.is_integer() else number


def _records(name: str, scope_fields: tuple[str, ...]) -> list[dict[str, Any]]:
    records = []
    for row in _read_csv(name):
        record = {field: row[field] for field in scope_fields}
        record["model"] = row["model_alias"]
        record.update({metric: _number(row[metric]) for metric in METRICS})
        records.append(record)
    return records


def export(target: Path = TARGET) -> Path:
    manifest_path = OUTPUTS / "model_score_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    dataset = json.loads((ROOT / "benchmark.json").read_text(encoding="utf-8"))
    capabilities = {
        model: list(dataset.get("model_capabilities", {}).get(model, ["text"]))
        for model in manifest["models"]
    }
    artifact = {
        "artifact_version": "ctc-arch-router-evidence-v1",
        "benchmark_version": manifest["benchmark_version"],
        "canonical_rows": manifest["canonical_rows"],
        "quality_gate_at_generation": manifest["quality_gate"],
        "base_formula": manifest["formula"],
        "efficiency_normalization": {
            "transform": "log10",
            "winsorization": [0.10, 0.90],
            "range": [0, 10],
            "direction": "lower_is_better"
        },
        "source_manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "models": manifest["models"],
        "capabilities": capabilities,
        "scopes": {
            "overall": _records("model_score_overall.csv", ()),
            "category": _records("model_score_by_category.csv", ("category",)),
            "difficulty": _records("model_score_by_difficulty.csv", ("difficulty",)),
            "category_difficulty": _records(
                "model_score_by_category_difficulty.csv", ("category", "difficulty")
            )
        }
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    print(export())
