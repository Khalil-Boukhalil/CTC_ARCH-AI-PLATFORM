from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


VALID_DIFFICULTIES = {"easy", "medium", "hard", "critical"}
VALID_MODALITIES = {"text", "vision"}
SECRET_PATTERN = re.compile(
    r"(?i)(authorization\s*[:=]\s*bearer\s+|(?:api[_-]?key|master[_-]?key)\s*[:=]\s*)"
    r"([^\s,;\"']+)"
)


@dataclass(frozen=True)
class ModelDefinition:
    alias: str
    provider_model: str | None = None
    capabilities: frozenset[str] = frozenset({"text"})
    input_cost_per_token: float | None = None
    output_cost_per_token: float | None = None

    def supports(self, modality: str) -> bool:
        return modality in self.capabilities


@dataclass(frozen=True)
class BenchmarkCase:
    id: str
    category: str
    difficulty: str
    prompt: str
    reference_answer: Any
    expected_facts: tuple[str, ...]
    required_behavior: tuple[str, ...]
    input_files: tuple[str, ...]
    supports_automatic_evaluation: bool
    modality: str = "text"
    evaluation: dict[str, Any] = field(default_factory=dict)
    rubric: tuple[dict[str, Any], ...] = ()
    max_output_tokens: int = 800

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "BenchmarkCase":
        return cls(
            id=value["id"],
            category=value["category"],
            difficulty=value["difficulty"],
            prompt=value["prompt"],
            reference_answer=value.get("reference_answer"),
            expected_facts=tuple(value.get("expected_facts", [])),
            required_behavior=tuple(value.get("required_behavior", [])),
            input_files=tuple(value.get("input_files", [])),
            supports_automatic_evaluation=bool(
                value.get("supports_automatic_evaluation", False)
            ),
            modality=value.get("modality", "text"),
            evaluation=dict(value.get("evaluation", {})),
            rubric=tuple(value.get("rubric", [])),
            max_output_tokens=int(value.get("max_output_tokens", 800)),
        )


def redact_secrets(value: Any) -> Any:
    """Recursively redact common credential forms without logging the secret."""
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            if re.fullmatch(
                r"(?i)(authorization|api[_-]?key|master[_-]?key|access[_-]?token|refresh[_-]?token|token)",
                key,
            ):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = redact_secrets(item)
        return redacted
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, str):
        return SECRET_PATTERN.sub(r"\1[REDACTED]", value)
    return value


def load_benchmark(path: Path) -> tuple[dict[str, Any], list[BenchmarkCase]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return raw, [BenchmarkCase.from_dict(case) for case in raw["cases"]]


def validate_benchmark(raw: dict[str, Any], root: Path) -> list[str]:
    errors: list[str] = []
    cases = raw.get("cases")
    if not isinstance(cases, list):
        return ["cases must be a list"]
    ids: set[str] = set()
    categories: dict[str, int] = {}
    expected_prefixes = set(raw.get("category_prefixes", {}).values())
    for index, item in enumerate(cases):
        where = f"cases[{index}]"
        for field_name in (
            "id", "category", "difficulty", "prompt", "reference_answer",
            "expected_facts", "required_behavior", "input_files",
            "supports_automatic_evaluation",
        ):
            if field_name not in item:
                errors.append(f"{where} missing {field_name}")
        case_id = item.get("id", "")
        if case_id in ids:
            errors.append(f"duplicate id {case_id}")
        ids.add(case_id)
        if not re.fullmatch(r"[A-Z]{2,3}-0[1-5]", case_id):
            errors.append(f"invalid id {case_id}")
        elif expected_prefixes and case_id.split("-")[0] not in expected_prefixes:
            errors.append(f"unexpected id prefix {case_id}")
        category = item.get("category", "")
        categories[category] = categories.get(category, 0) + 1
        if item.get("difficulty") not in VALID_DIFFICULTIES:
            errors.append(f"{case_id}: invalid difficulty")
        if item.get("modality", "text") not in VALID_MODALITIES:
            errors.append(f"{case_id}: invalid modality")
        for relative in item.get("input_files", []):
            target = (root / relative).resolve()
            try:
                target.relative_to(root.resolve())
            except ValueError:
                errors.append(f"{case_id}: input escapes benchmark root: {relative}")
            if not target.is_file():
                errors.append(f"{case_id}: missing input file: {relative}")
    configured_categories = set(raw.get("categories", []))
    if set(categories) != configured_categories:
        errors.append("case categories do not match configured categories")
    for category in configured_categories:
        if categories.get(category) != 5:
            errors.append(f"{category}: expected 5 cases, found {categories.get(category, 0)}")
    if len(cases) != 50:
        errors.append(f"expected 50 cases, found {len(cases)}")
    return errors


def discover_models_from_litellm_config(
    path: Path, capability_overrides: dict[str, Iterable[str]] | None = None
) -> list[ModelDefinition]:
    """Read aliases/provider models from the repository YAML without a YAML dependency.

    This intentionally recognizes only entries nested under model_list. It does not
    expand environment variables and therefore cannot expose provider credentials.
    """
    aliases: list[tuple[str, str | None]] = []
    current_alias: str | None = None
    current_provider: str | None = None
    in_model_list = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.match(r"^model_list\s*:\s*$", line):
            in_model_list = True
            continue
        if in_model_list and line and not line.startswith((" ", "#")):
            break
        alias_match = re.match(r"^\s{2}-\s+model_name\s*:\s*([^#]+?)\s*$", line)
        if alias_match and in_model_list:
            if current_alias:
                aliases.append((current_alias, current_provider))
            current_alias = alias_match.group(1).strip(" '\"")
            current_provider = None
            continue
        provider_match = re.match(r"^\s{6}model\s*:\s*([^#]+?)\s*$", line)
        if provider_match and current_alias:
            current_provider = provider_match.group(1).strip(" '\"")
    if current_alias:
        aliases.append((current_alias, current_provider))
    overrides = capability_overrides or {}
    return [
        ModelDefinition(
            alias=alias,
            provider_model=provider,
            capabilities=frozenset(overrides.get(alias, ("text",))),
        )
        for alias, provider in aliases
    ]


def eligible_pairs(
    cases: Iterable[BenchmarkCase], models: Iterable[ModelDefinition]
) -> list[tuple[BenchmarkCase, ModelDefinition, str]]:
    pairs = []
    for case in cases:
        for model in models:
            status = "PENDING" if model.supports(case.modality) else "SKIPPED_UNSUPPORTED"
            pairs.append((case, model, status))
    return pairs
