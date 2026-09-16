from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from pathlib import PurePath
from typing import Sequence

from .policy import RouterPolicy


def _patterns(*patterns: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns)


REASONING_SIGNALS = _patterns(
    r"\b(explain|why|reason|infer|deduce|diagnos(?:e|is))\b",
    r"\b(compare|contrast|evaluate|assess|trade[- ]?offs?)\b",
    r"\b(analy[sz]e|synthesi[sz]e|reconcile|dependency|root cause)\b",
    r"\b(optimi[sz]e|minimi[sz]e|maximi[sz]e|prioriti[sz]e|allocate)\b",
    r"\b(contradiction|conflict(?:ing)?|exactly one|prove|critical path)\b",
    r"\b(plan|strategy|recommend(?:ation)?|best (?:approach|option|solution))\b",
)
CONSTRAINT_SIGNALS = _patterns(
    r"\b(must|shall|required?|only|exactly|at least|at most|no more than)\b",
    r"\b(do not|don't|without|avoid|exclude|cannot|must not|never)\b",
    r"\b(if|unless|when|where|otherwise|then)\b",
    r"\b(return|respond|write)\b.{0,35}\b(json|csv|table|code|format|keys?)\b",
    r"\b(rounded?|zero[- ]?padded|alphabetically|concise|word limit)\b|\b\d+\s*-\s*\d+\s+words?\b",
)
MATH_SIGNALS = _patterns(
    r"(?:\d[\d,.]*\s*[%x×+*/=-]|[$€£]\s*\d|\bUSD\s*\d)",
    r"\b(calculate|compute|arithmetic|formula|equation|percentage|percent)\b",
    r"\b(total|subtotal|variance|retention|discount|waste|rate|quantity|cost)\b",
    r"\b(weighted|estimate|reconcile|aggregate|optimi[sz]e|expected value|critical[_ -]?path)\b",
    r"\b(boq|qs|certificate|provisional sum|payroll|area|volume|duration)\b",
)
OPERATION_SIGNALS = _patterns(
    r"\b(extract|read|identify|list)\b",
    r"\b(calculate|compute|convert|aggregate|measure)\b",
    r"\b(compare|evaluate|check|validate|reconcile)\b",
    r"\b(explain|summari[sz]e|describe|draft|write|rewrite)\b",
    r"\b(recommend|select|prioriti[sz]e|rank|plan|schedule|allocate)\b",
    r"\b(transform|preserve|apply|deduct|add|replace|normalize)\b",
)


@dataclass(frozen=True)
class ComplexityInput:
    prompt: str
    context_text: str = ""
    input_files: tuple[str, ...] = ()
    approximate_file_bytes: int = 0


@dataclass(frozen=True)
class ComplexityComponents:
    reasoning: float
    constraints: float
    tokens: float
    files: float
    math: float
    task_depth: float


@dataclass(frozen=True)
class ComplexityResult:
    components: ComplexityComponents
    final_score: float
    difficulty: str
    estimated_tokens: int
    signal_counts: dict[str, int]

    def as_dict(self) -> dict:
        return {
            "components": asdict(self.components),
            "final_score": self.final_score,
            "difficulty": self.difficulty,
            "estimated_tokens": self.estimated_tokens,
            "signal_counts": dict(self.signal_counts),
        }


def _match_count(patterns: Sequence[re.Pattern[str]], text: str) -> int:
    return sum(len(pattern.findall(text)) for pattern in patterns)


def estimate_tokens(text: str) -> int:
    """Small dependency-free estimate; production may replace it with a tokenizer."""
    if not text:
        return 0
    words = len(re.findall(r"\S+", text))
    return max(words, math.ceil(len(text) / 4))


class ComplexityEngine:
    def __init__(self, policy: RouterPolicy):
        self.policy = policy

    def score(self, item: ComplexityInput) -> ComplexityResult:
        prompt = " ".join(item.prompt.split())
        combined = f"{item.context_text}\n{prompt}".strip()
        reasoning_count = _match_count(REASONING_SIGNALS, prompt)
        constraint_count = _match_count(CONSTRAINT_SIGNALS, prompt)
        math_count = _match_count(MATH_SIGNALS, combined)
        operation_count = sum(bool(pattern.search(prompt)) for pattern in OPERATION_SIGNALS)

        reasoning = min(100.0, 8 + 16 * reasoning_count)
        if re.search(r"\b(exactly one|contradiction|dependency|critical[_ -]?path)\b", prompt, re.I):
            reasoning = max(reasoning, 88.0)
        if re.search(r"\b(optimi[sz]e|minimi[sz]e|allocate)\b", prompt, re.I):
            reasoning = max(reasoning, 78.0)
        if re.search(r"\b(before|after|adjacent|path|option)\b", prompt, re.I):
            reasoning = max(reasoning, 42.0)
        if re.search(r"\b(compare|evaluate)\b", prompt, re.I) and re.search(
            r"\b(replace|normalize|select|recommend|difference)\b", prompt, re.I
        ):
            reasoning = max(reasoning, 68.0)
        if re.search(r"\b(tie|lexicographic|negative duration|no mitigation)\b", prompt, re.I):
            reasoning = max(reasoning, 62.0)
        if operation_count >= 3:
            reasoning += min(18.0, 6.0 * (operation_count - 2))
        reasoning = min(100.0, reasoning)

        constraints = min(100.0, 5 + 13 * constraint_count)
        if re.search(r"\b(conflict(?:ing)?|contradiction|exactly one)\b", prompt, re.I):
            constraints = min(100.0, constraints + 25)
        if re.search(r"\b(if|unless|otherwise)\b", prompt, re.I):
            constraints = min(100.0, constraints + 10)
        listed_requirements = len(re.findall(
            r"(?:,|;)\s*(?:and\s+)?(?:do not|no |include|[a-z_]+(?:\s+[a-z_]+){0,2}(?:,|\b))",
            prompt,
            re.I,
        ))
        constraints = min(100.0, constraints + min(24, listed_requirements * 4))
        interaction_count = len(re.findall(
            r"\b(before|after|adjacent|only|exactly|tie|while|where|then)\b",
            prompt,
            re.I,
        ))
        if interaction_count >= 2:
            constraints = min(100.0, constraints + min(30, interaction_count * 6))

        token_count = estimate_tokens(combined) + math.ceil(item.approximate_file_bytes / 4)
        if token_count <= 128:
            tokens = token_count / 128 * 18
        elif token_count <= 1024:
            tokens = 18 + (token_count - 128) / 896 * 27
        elif token_count <= 8192:
            tokens = 45 + (token_count - 1024) / 7168 * 35
        else:
            tokens = min(100.0, 80 + math.log2(token_count / 8192) * 8)

        file_count = len(item.input_files)
        extensions = {PurePath(path).suffix.casefold() for path in item.input_files}
        structured = bool(extensions & {".csv", ".tsv", ".xls", ".xlsx", ".json"})
        file_score = 0.0
        if file_count:
            file_score = 25 + min(25, (file_count - 1) * 12)
            if structured:
                file_score += 12
            if extensions & {".png", ".jpg", ".jpeg", ".webp", ".tiff"}:
                file_score += min(35, item.approximate_file_bytes / 900)
            if file_count > 1 or re.search(r"\b(across|cross[- ]file|compare).{0,30}(files?|documents?)\b", prompt, re.I):
                file_score += 25
            if item.approximate_file_bytes > 1_000_000:
                file_score += 10
        files = min(100.0, file_score)

        math_score = 0.0 if math_count == 0 else min(100.0, 15 + 15 * math_count)
        numeric_literals = len(re.findall(r"(?<!\w)\d[\d,.]*(?:%|\b)", combined))
        if numeric_literals >= 4:
            math_score = min(100.0, math_score + min(25, numeric_literals * 2))
        if re.search(r"\b(weighted|retention|discount.*then|reconcile|aggregate|optimi[sz]e)\b", combined, re.I):
            math_score = max(math_score, 72.0)
        math_steps = sum(bool(re.search(pattern, prompt, re.I)) for pattern in (
            r"\b(add|plus)\b", r"\b(deduct|minus|omission)\b",
            r"\b(apply|multiply|rate)\b", r"\b(compare|difference|variance)\b",
            r"\b(total|aggregate|cumulative)\b",
        ))
        if math_count and math_steps >= 3:
            math_score = max(math_score, min(100.0, 58 + 8 * math_steps))

        depth = 8 + operation_count * 14
        sequential_count = len(re.findall(r"\b(then|after|before|first|next|finally|plus|and then)\b", prompt, re.I))
        depth += min(28, sequential_count * 7)
        if operation_count >= 3:
            depth += 16
        if re.search(r"\b(analysis|analy[sz]e).{0,80}\b(recommend|explain|compare)\b", prompt, re.I):
            depth += 15
        output_fields = 0
        output_match = re.search(r"\b(?:with|as)\s+([^.!]{0,180})", prompt, re.I)
        if output_match:
            output_fields = len(re.findall(r"\b[a-z][a-z0-9_]*\b", output_match.group(1)))
            depth += min(24, max(0, output_fields - 3) * 3)
        if re.search(r"\b(tie|empty|negative|missing|null|raise ValueError)\b", prompt, re.I):
            depth += 12
        if re.search(r"\b(headings?|include|stating that)\b", prompt, re.I):
            depth += 10
        if constraint_count >= 3:
            depth += min(20, (constraint_count - 2) * 5)
        if reasoning_count >= 3:
            depth += min(30, (reasoning_count - 2) * 10)
        task_depth = min(100.0, depth)

        component_values = {
            "reasoning": reasoning,
            "constraints": constraints,
            "tokens": tokens,
            "files": files,
            "math": math_score,
            "task_depth": task_depth,
        }
        final = sum(
            self.policy.complexity_weights[name] * value
            for name, value in component_values.items()
        )
        final = round(max(0.0, min(100.0, final)), 2)
        components = ComplexityComponents(**{
            name: round(max(0.0, min(100.0, value)), 2)
            for name, value in component_values.items()
        })
        return ComplexityResult(
            components=components,
            final_score=final,
            difficulty=self.policy.active_thresholds.difficulty(final),
            estimated_tokens=token_count,
            signal_counts={
                "reasoning": reasoning_count,
                "constraints": constraint_count,
                "math": math_count,
                "operations": operation_count,
                "files": file_count,
            },
        )
