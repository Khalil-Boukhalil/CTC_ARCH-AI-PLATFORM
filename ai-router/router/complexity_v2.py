"""Complexity Engine V2.

V2 keeps the V1 contract (bounded 0-100 components, a weighted linear score,
policy thresholds) but changes *what* each component measures, based on the
structural failure analysis of Router V1:

* V1 counted numeric literals (including inside attached documents) as "math";
  V2 measures the depth of the computation chain requested in the prompt.
* V1 counted function words (if/only/where/then) as "constraints"; V2 counts
  substantive constraint clauses and separates output-format instructions.
* V1 turned PNG bytes into tokens; V2 gives images a fixed perception cost.
* V1 had no signal for professional consequence (tender, certificate, safety
  claims) nor for judgment / verification burden (open-ended synthesis, edge
  cases, tie-breaks). V2 adds `risk` and `judgment` as explicit components.

Every component exposes the matched signals so a decision can be explained
from the routing preview or the decision log. The engine is deterministic and
uses no model calls.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import PurePath
from typing import Iterable

from .complexity import ComplexityInput, estimate_tokens
from .policy import RouterPolicy


COMPONENT_NAMES_V2 = (
    "reasoning", "constraints", "context", "artifacts",
    "computation", "task_depth", "risk", "judgment",
)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tiff", ".gif", ".bmp"}
STRUCTURED_EXTENSIONS = {".csv", ".tsv", ".xls", ".xlsx", ".json"}
COMPOSITE_VISUAL = re.compile(r"\b(dashboard|multi-panel|multiple (?:charts|tables|panels)|annotated|schedule image)\b", re.IGNORECASE)
IMAGE_TOKEN_ALLOWANCE = 400  # fixed token allowance per image; PNG bytes are not tokens


def _compile(*patterns: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns)


def _single(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


# --- reasoning: inference depth -------------------------------------------
RULE_STATEMENTS = _single(
    r"\b(must|cannot|can only|can't|only after|only before|immediately (?:before|after)|"
    r"not adjacent|adjacent to|is last|is first|before|after)\b",
)
INFERENCE_VERBS = _single(
    r"\b(infer|deduce|determine|decide|identify which|which (?:path|bid|option|candidate)|"
    r"select(?:ed)?|choose|prioriti[sz]e|rank(?:ing)?|compare|evaluate|assess|justify|"
    r"recommend(?:ation|ing)?|normali[sz]ed? basis|like-for-like|compliant|satisf(?:y|ies)|"
    r"analy[sz]e|interpret|reconcile|decision tree)\b",
)
OPTIMIZATION = _single(
    r"\b(minimi[sz]e|maximi[sz]e|optimi[sz]e|shortest|longest|earliest|latest|lowest|"
    r"highest|largest|smallest|best|prefer(?:red)?|critical path|higher|lower|better)\b",
)
COUNTERFACTUAL = _single(
    r"\b(slips?|delayed|accelerated|becomes|no mitigation|what if|impact|"
    r"changes? rank|after normali[sz]ation|remaining|float)\b",
)
UNCERTAINTY = _single(r"\b(chance|probability|expected value|likely|uncertain(?:ty)?|risk-adjusted|ambiguous|whether)\b")
LOGIC_PUZZLE = _single(
    r"\b(exactly one (?:statement|of)|is true|is not lowest|assume exactly|"
    r"all \w+ \w+ are|if all|if impossible|or \w+ null if)\b",
)

ALTERNATIVE_NOUNS = _single(r"\b(paths?|options?|bids?|candidates?|slots?|alternatives?|scenarios?|statements?)\b")
ALTERNATIVE_LABELS = re.compile(
    r"\b(?:(?:Bid|Option|Candidate|Path|Statement|Scenario|Alternative)\s+[A-Z0-9]{1,2}|[A-Z](?:-[A-Z])+|\(\d\)|"
    r"(?:Mon|Tue|Wed|Thu|Fri)\s+\d{1,2}:\d{2}|"
    r"[A-Z](?=\s+(?:scores?|is|includes?|lacks|places|satisfies|excludes?|costs?|USD)\b))\b",
)

# --- constraints: interacting substantive requirements ---------------------
FORMAT_CLAUSE = _single(
    r"\b(return|respond|output|write only|use no imports|json only|keyed by|"
    r"as \{|rounded?|alphabetically|zero[- ]?padded|\d+\s*-\s*\d+ words?|"
    r"keys?\b|format|one[- ]paragraph|concise)",
)
SUBSTANTIVE_CONSTRAINT = _single(
    r"\b(must|cannot|can only|can't|at least|at most|no more than|exactly|unless|"
    r"only (?:if|when|after|before|on|full)|prefer|tie|when either|ties keep|"
    r"immediately|not adjacent|adjacent|last|first|applies only|not on|excluding)\b",
)
FORMAT_PREFIX = _single(
    r"(^\s*(?:return|respond|output)\s+(?:json\s+only|only\s+json|json)\s*(?:as\s*\{[^}]*\}|with(?:\s+keys?)?)?)|\bjson only\b",
)
PROHIBITION = _single(r"\b(do not|don't|never|avoid|without|must not)\b")
ENTITY_TOKENS = _single(
    r"\b(?:[A-Z][a-z]{2,}|[A-Z]{1,3}\d{1,2}|[A-Z]-[A-Z](?:-[A-Z])*|"
    r"(?:Bid|Option|Candidate|Crew|Room|Path|Zone|Task|Activity|Statement)\s+[A-Z0-9]+)\b",
)
CONSTRAINT_ENTITY_STOPWORDS = {
    "Return", "Rules", "Tasks", "Use", "Write", "Do", "Draft", "Read", "The", "When",
    "For", "From", "Using", "Include", "Check", "Assume", "Keep", "Compute", "Calculate",
    "Analyze", "Extract", "Prepare", "Compare", "Convert", "Aggregate", "Measure", "Apply",
    "Retention", "Regular", "Original", "Approved", "Previous", "Work", "Activities",
    "Synthetic", "Three", "Four", "Five", "Two", "One", "Six", "All", "Exactly", "Return",
    "Json", "Mon", "Tue", "Wed", "Thu", "Fri", "Monday", "Tuesday", "Wednesday", "Thursday",
    "Friday", "Saturday", "Sunday", "August", "September", "October", "November", "December",
    "January", "February", "March", "April", "May", "June", "July", "Usd", "Python",
}

# --- computation: chain depth ----------------------------------------------
COMPUTATION_OPERATIONS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern, re.IGNORECASE))
    for name, pattern in (
        ("aggregate", r"\b(total|subtotal|sum|aggregate|cumulative|grand total|overall|combined|count)\b"),
        ("percentage", r"(\d\s*%|\bpercent(?:age)?\b|\bdiscount\b|\bwaste\b|\bcontingency\b|"
                       r"\bretention\b|\ballowance\b|\bwastage\b|\bpreliminaries\b)"),
        ("rate", r"(\bper\s+(?:m2|m3|unit|hour|day|m\b)|/unit|/hour|\brate\b|\bat USD\b|\btimes\b|\*)"),
        ("deduction", r"\b(deduct|minus|omission|omitting|less|net|exclude|excludes|not on)\b"),
        ("comparison", r"\b(difference|variance|compare|lower|higher|against|within|cap|limit|exceed|behind|overrun)\b"),
        ("weighted", r"\b(weighted|weight|matrix)\b"),
        ("rounding", r"\b(round(?:ed|ing)?|nearest|full trucks|zero[- ]padded)\b"),
        ("temporal", r"\b(days? (?:after|before)|minus \w+ days|lead days|calendar days|duration|"
                     r"start day|finish day|total duration|hours? \d+ minutes|plus \d+ hours?|"
                     r"into total minutes|working days|due date|order date)\b"),
        ("conditional", r"\b(where .* (?:after|above|below|over|exceeds|is)|only (?:to|on|if)|"
                        r"applies only|if .* then|when .* above|above \d+)\b"),
        ("probability", r"\b(expected value|chance|probability|likely)\b"),
        ("conversion", r"\b(convert|expressed (?:out of|as|in)|out of 100|normali[sz]e)\b"),
        ("geometry", r"(\b\d+(?:\.\d+)?\s*m\s+(?:by|x)\s*\d|\b(?:long|wide|deep|high|thick)\b|\bvolume\b|"
                     r"\barea\b(?! schedule)|\bopenings?\b|\bvoid\b)"),
        ("grouping", r"\b(group(?:ed|ing)?|summ(?:ing|ed)|by (?:package|code|item|level|room|crew|zone)|"
                     r"for each|per (?:row|item|package|code)|\w+ totals|keyed by)\b"),
    )
)
CODING_CONTEXT = re.compile(r"\b(function|code|script|class)\b", re.IGNORECASE)
NUMERIC_LITERAL = re.compile(r"(?<![A-Za-z_])\d[\d,]*(?:\.\d+)?(?:%|\b)")
# Concepts whose computation procedure is implied by domain convention rather than
# spelled out in the prompt (the model must infer the procedure, not just apply it).
DOMAIN_CONCEPTS = re.compile(
    r"\b(retention|certificates?|provisional sums?|adjusted contract|previous (?:certificates|payments)|"
    r"critical path|float|expected value|weighted|cumulative|normali[sz]ed?|overtime|payroll|"
    r"valuation|purchase order|po limit|like-for-like|materials on site|"
    r"variations?|omissions?|net to date|current certificate|amount due)\b",
    re.IGNORECASE,
)

# --- task depth: distinct stages -------------------------------------------
STAGE_VERBS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern, re.IGNORECASE))
    for name, pattern in (
        ("extract", r"\b(extract|read|identify|list|find)\b"),
        ("compute", r"\b(calculate|compute|convert|aggregate|measure|apply|determine|score)\b"),
        ("compare", r"\b(compare|evaluate|check|validate|reconcile|flag|verify)\b"),
        ("compose", r"\b(explain|summari[sz]e|describe|draft|write|rewrite|prepare|compose|announce)\b"),
        ("decide", r"\b(recommend|select|prioriti[sz]e|rank|plan|schedule|allocate|sequence|assign|choose)\b"),
        ("transform", r"\b(transform|preserve|normali[sz]e|replace|deduct|add|join(?:ed)?|uppercase|pad(?:ded)?|group|map(?:ping)?)\b"),
        ("handle", r"\b(raise|null|empty|missing|impossible|error|invalid|negative)\b"),
    )
)
NON_TRIVIAL_STAGES = frozenset({"compute", "compare", "decide", "transform", "handle"})
SEQUENCE_MARKERS = _single(r"\b(then|after that|first|next|finally|plus|and then|before|followed by)\b")
OUTPUT_SPEC = re.compile(
    r"\b(?:with|keys?)\s+((?:[a-z][a-z0-9_]*(?:\s+keyed\s+by\s+[a-z_]+)?(?:\s*,\s*|\s+and\s+|\s+plus\s+))*[a-z][a-z0-9_]*)",
    re.IGNORECASE,
)
OUTPUT_ANCHOR = re.compile(r"(return(?:ing|s)?|with keys?|json only)", re.IGNORECASE)
IDENTIFIER = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", re.IGNORECASE)
NESTED_OUTPUT = _single(r"\b(keyed by|mapping|as a list|list of|containing|schedule mapping|tuple|dictionary|nested)\b")
SECTIONS = _single(r"\b(headings?|sections?|status, variance|title(?:d|s)?\b)")

# --- risk: consequence sensitivity -----------------------------------------
STAKES_TERMS = _single(
    r"\b(tender|bid(?:der)?s?|contract(?:ual)?|certificate|certification|valuation|invoice|"
    r"payment|payroll|claim(?:ed)?|legal|liability|entitlement|safety|compliance|regulatory|"
    r"executive|client|approval|delay notice|extension of time|purchase order|po limit|"
    r"disciplinary|programme|critical path)\b",
)
CLAIM_PROHIBITION = _single(
    r"\b(do not|don't|never|avoid)\b[^.]{0,80}\b(claim|promise|introduce|express|make|state|"
    r"judg(?:e|ment)|conclusion|opinion|commitment|blame|language)s?\b",
)
EXTERNAL_AUDIENCE = _single(r"\b(client|bidders?|consultant|stakeholders?|staff|team|contractor|supplier)\b")

# --- judgment: open-ended synthesis and verification burden -----------------
DECIDE_VERB = _single(
    r"\b(recommend|select|prioriti[sz]e|rank|schedule|allocate|assign|choose|evaluate|compare|"
    r"determine|decide|normali[sz]e|justify|within (?:po|limit|cap))\b",
)
COMPOSE_VERB = _single(r"\b(draft|write|rewrite|prepare|compose|create|produce|announce)\b")
DELIVERABLE_SENTENCE = _single(r"\b(rewrite|rephrase|proofread)\b")
DELIVERABLE_SHORT = _single(r"\b(email|announcement|clarification|paragraph|message|response|note)\b")
DELIVERABLE_LONG = _single(r"\b(narrative|rationale|update with headings|executive update|report|proposal|brief(?:ing)?|memo)\b")
INCLUSION_LIST = _single(
    r"\b(include|including|emphasi[sz]ing|balances?|covering|stating|acknowledge|explain that|"
    r"state that|asking|thanking|telling|confirming)\b",
)
EDGE_CASES = _single(
    r"\b(null|impossible|tie|ties|equal totals|negative|empty|missing|raise ValueError|"
    r"invalid|lexicographic(?:ally)?|zero[- ]padded|rounded up|only full|when either|"
    r"otherwise|unless|if any|whether any)\b",
)
TONE_JUDGMENT = _single(r"\b(neutral|tone|professional(?:ly)?|concise(?:ly)?|balance[sd]?|flexible|appropriate)\b")


def _count(patterns: Iterable[re.Pattern[str]], text: str) -> int:
    return sum(len(pattern.findall(text)) for pattern in patterns)


def _distinct(patterns: Iterable[re.Pattern[str]], text: str) -> int:
    return sum(bool(pattern.search(text)) for pattern in patterns)


def _saturating(count: float, per_unit: float, cap: float) -> float:
    """Linear growth with a hard cap; keeps every component interpretable."""
    return min(cap, per_unit * count)


def _clauses(prompt: str) -> list[str]:
    return [clause.strip() for clause in re.split(r"[.;:\n]+", prompt) if clause.strip()]


@dataclass(frozen=True)
class ComplexityResultV2:
    components: dict[str, float]
    final_score: float
    difficulty: str
    estimated_tokens: int
    signal_counts: dict[str, int]
    signals: dict[str, list[str]]
    aggregation_exponent: float = 1.0

    def as_dict(self) -> dict:
        return {
            "engine": "v2",
            "aggregation_exponent": self.aggregation_exponent,
            "components": dict(self.components),
            "final_score": self.final_score,
            "difficulty": self.difficulty,
            "estimated_tokens": self.estimated_tokens,
            "signal_counts": dict(self.signal_counts),
            "signals": {name: list(values) for name, values in self.signals.items()},
        }


class ComplexityEngineV2:
    def __init__(self, policy: RouterPolicy):
        self.policy = policy
        missing = set(COMPONENT_NAMES_V2) - set(policy.complexity_weights)
        if missing:
            raise ValueError(f"policy lacks V2 complexity weights for {sorted(missing)}")

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _output_fields(prompt: str) -> list[str]:
        """Requested output identifiers (snake_case keys such as net_to_date).

        Only identifiers after the last output instruction ("Return JSON only with",
        "with keys", "returning") count; earlier identifiers are usually input columns.
        """
        segment = prompt
        anchors = list(OUTPUT_ANCHOR.finditer(prompt))
        if anchors:
            segment = prompt[anchors[-1].start():]
        return sorted(set(token.lower() for token in IDENTIFIER.findall(segment)))

    @staticmethod
    def _alternatives(prompt: str) -> set[str]:
        """Enumerated alternatives the answer must compare (Bid A/B, paths A-B-D, slots)."""
        if not ALTERNATIVE_NOUNS.search(prompt):
            return set()
        return set(ALTERNATIVE_LABELS.findall(prompt))

    @staticmethod
    def _entities(clauses: Iterable[str]) -> set[str]:
        """Named entities referenced by constraint clauses (labels, codes, proper names).

        Clause-initial capitalised words are ignored: they are sentence starts, not
        entities. Codes such as I1/Z3, labels such as "Bid A" and mid-clause names
        (Lina, Alpha) are kept.
        """
        found: set[str] = set()
        for clause in clauses:
            words = clause.split()
            first = words[0] if words else ""
            for token in ENTITY_TOKENS.findall(clause):
                if token in CONSTRAINT_ENTITY_STOPWORDS or token == first:
                    continue
                found.add(token)
        return found

    def _aggregate(self, components: dict[str, float]) -> float:
        """Weighted power mean: p=1 is the linear V1 form; p>1 lets an individually
        demanding component dominate (a pure logic puzzle stays hard even with zero
        arithmetic). The exponent is policy-configured and reported in metadata."""
        p = self.policy.aggregation_exponent
        weights = self.policy.complexity_weights
        if p == 1:
            return sum(weights[name] * components[name] for name in COMPONENT_NAMES_V2)
        return sum(weights[name] * components[name] ** p for name in COMPONENT_NAMES_V2) ** (1.0 / p)

    # ------------------------------------------------------------------ scoring
    def score(self, item: ComplexityInput) -> ComplexityResultV2:
        raw_prompt = " ".join(item.prompt.split())
        # JSON key names and identifiers carry semantics (net_variance_usd, critical_path);
        # underscores are treated as spaces for signal matching only.
        prompt = raw_prompt.replace("_", " ")
        clauses = _clauses(prompt)
        format_clauses = [clause for clause in clauses if FORMAT_CLAUSE.search(clause)]
        substantive_clauses = []
        for clause in clauses:
            if re.match(r"^\s*(use no imports|write only python code)", clause, re.I):
                continue
            stripped = FORMAT_PREFIX.sub(" ", clause)
            if SUBSTANTIVE_CONSTRAINT.search(stripped):
                substantive_clauses.append(stripped.strip())
        signals: dict[str, list[str]] = {name: [] for name in COMPONENT_NAMES_V2}

        # reasoning -----------------------------------------------------------
        rules = len(RULE_STATEMENTS.findall(prompt))
        inference = len(set(word.lower() for word in INFERENCE_VERBS.findall(prompt)))
        optimization = len(set(word.lower() for word in OPTIMIZATION.findall(prompt)))
        counterfactual = len(set(word.lower() for word in COUNTERFACTUAL.findall(prompt)))
        puzzle = len(LOGIC_PUZZLE.findall(prompt))
        uncertainty = len(set(word.lower() for word in UNCERTAINTY.findall(prompt)))
        reasoning = 5.0
        reasoning += _saturating(uncertainty, 12, 24)
        reasoning += _saturating(rules, 8, 32)
        reasoning += _saturating(inference, 12, 30)
        reasoning += _saturating(optimization, 10, 20)
        reasoning += _saturating(counterfactual, 10, 20)
        reasoning += _saturating(puzzle, 22, 44)
        alternatives = len(self._alternatives(prompt))
        reasoning += _saturating(max(0, alternatives - 1), 8, 24)
        if rules >= 2 and (optimization or puzzle):
            reasoning += 12  # constraint satisfaction with an objective
        signals["reasoning"] = [
            f"rule_statements={rules}", f"inference_verbs={inference}",
            f"optimization={optimization}", f"counterfactual={counterfactual}", f"logic_puzzle={puzzle}",
            f"alternatives={alternatives}", f"uncertainty={uncertainty}",
        ]

        # constraints ---------------------------------------------------------
        substantive = len(substantive_clauses)
        prohibitions = len(PROHIBITION.findall(prompt))
        format_count = len(format_clauses)
        constraint_entities = self._entities(substantive_clauses)
        constraints = 5.0
        constraints += _saturating(substantive, 12, 48)
        constraints += _saturating(prohibitions, 6, 18)
        constraints += _saturating(format_count, 3, 9)
        if substantive >= 2 and len(constraint_entities) >= 2:
            constraints += _saturating(len(constraint_entities) - 1, 5, 20)
        signals["constraints"] = [
            f"substantive_clauses={substantive}", f"prohibitions={prohibitions}",
            f"format_clauses={format_count}", f"constraint_entities={len(constraint_entities)}",
        ]

        # context -------------------------------------------------------------
        extensions = [PurePath(path).suffix.casefold() for path in item.input_files]
        image_count = sum(extension in IMAGE_EXTENSIONS for extension in extensions)
        text_file_bytes = item.approximate_file_bytes if image_count == 0 else 0
        token_count = (
            estimate_tokens(f"{item.context_text}\n{prompt}".strip())
            + math.ceil(text_file_bytes / 4)
            + image_count * IMAGE_TOKEN_ALLOWANCE
        )
        if token_count <= 128:
            context = token_count / 128 * 18
        elif token_count <= 1024:
            context = 18 + (token_count - 128) / 896 * 27
        elif token_count <= 8192:
            context = 45 + (token_count - 1024) / 7168 * 35
        else:
            context = min(100.0, 80 + math.log2(token_count / 8192) * 8)
        signals["context"] = [f"estimated_tokens={token_count}", f"images={image_count}"]

        # artifacts -----------------------------------------------------------
        file_count = len(item.input_files)
        structured = any(extension in STRUCTURED_EXTENSIONS for extension in extensions)
        cross_source = bool(re.search(
            r"\b(compare|against|across|reconcile|both|each)\b[^.]{0,60}\b(files?|documents?|sources?|"
            r"instruction|quotation|attached)\b", prompt, re.I,
        )) or file_count > 1
        per_row = bool(re.search(r"\b(for each|each \w+ row|per (?:row|item|package|code)|by (?:package|code|item|level)|keyed by)\b", prompt, re.I))
        artifacts = 0.0
        if file_count or image_count:
            artifacts = 25 + _saturating(max(0, file_count - 1), 12, 24)
            if structured:
                artifacts += 12
            if image_count:
                artifacts += 8  # perception burden of reading values off an image
                if COMPOSITE_VISUAL.search(prompt):
                    artifacts += 10  # several visual elements must be read and related
            if cross_source:
                artifacts += 20
            if per_row:
                artifacts += 12
        signals["artifacts"] = [
            f"files={file_count}", f"structured={structured}", f"images={image_count}",
            f"cross_source={cross_source}", f"per_row={per_row}",
        ]

        # computation ---------------------------------------------------------
        operations = [name for name, pattern in COMPUTATION_OPERATIONS if pattern.search(prompt)]
        numerals = len(NUMERIC_LITERAL.findall(prompt))
        output_fields = self._output_fields(raw_prompt)
        domain = sorted(set(word.lower() for word in DOMAIN_CONCEPTS.findall(prompt)))
        computation = 0.0
        if operations and (numerals >= 1 or file_count or image_count or CODING_CONTEXT.search(prompt)):
            operation_units = len(operations) + ("grouping" in operations)
            computation = 8 + _saturating(operation_units, 6, 36)
            computation += _saturating(numerals, 1.5, 12)
            computation += _saturating(max(0, len(output_fields) - 1), 4, 16)
            computation += _saturating(len(domain), 12, 36)
            if "conditional" in operations and len(operations) >= 3:
                computation += 6
        signals["computation"] = [f"operations={','.join(operations) or 'none'}", f"numerals={numerals}", f"output_fields={len(output_fields)}", f"domain_concepts={','.join(domain) or 'none'}"]

        # task depth ----------------------------------------------------------
        stages = [name for name, pattern in STAGE_VERBS if pattern.search(prompt)]
        # extract/compose appear in almost every request; only the transforming
        # stages (compute, compare, decide, transform, handle) add depth.
        substantive_stages = [name for name in stages if name in NON_TRIVIAL_STAGES]
        sequence = len(SEQUENCE_MARKERS.findall(prompt))
        nested = bool(NESTED_OUTPUT.search(prompt))
        sections = bool(SECTIONS.search(prompt))
        task_depth = 6 + _saturating(len(substantive_stages), 10, 40)
        task_depth += _saturating(sequence, 4, 16)
        task_depth += _saturating(max(0, len(output_fields) - 2), 3, 12)
        task_depth += 8 if nested else 0
        task_depth += 8 if sections else 0
        signals["task_depth"] = [
            f"stages={','.join(stages) or 'none'}", f"sequence_markers={sequence}",
            f"output_fields={len(output_fields)}", f"nested_output={bool(nested)}", f"sections={sections}",
        ]

        # risk ----------------------------------------------------------------
        stakes = set(word.lower() for word in STAKES_TERMS.findall(prompt))
        claim_prohibitions = len(CLAIM_PROHIBITION.findall(prompt))
        audience = bool(EXTERNAL_AUDIENCE.search(prompt)) and bool(COMPOSE_VERB.search(prompt))
        acted_upon = bool(COMPOSE_VERB.search(prompt)) or bool(DECIDE_VERB.search(prompt))
        risk = 0.0
        risk += _saturating(len(stakes), 10 if acted_upon else 5, 40)
        risk += _saturating(claim_prohibitions, 22, 44)
        risk += 8 if audience else 0
        signals["risk"] = [f"stakes={','.join(sorted(stakes)) or 'none'}", f"claim_prohibitions={claim_prohibitions}", f"external_audience={audience}", f"acted_upon={acted_upon}"]

        # judgment ------------------------------------------------------------
        deliverable = 0.0
        composing = bool(COMPOSE_VERB.search(prompt))
        if composing and DELIVERABLE_LONG.search(prompt):
            deliverable = 36
        elif composing and DELIVERABLE_SHORT.search(prompt):
            deliverable = 24
        elif DELIVERABLE_SENTENCE.search(prompt):
            deliverable = 10
        inclusions = len(INCLUSION_LIST.findall(prompt)) if deliverable else 0
        edge_cases = len(set(word.lower() for word in EDGE_CASES.findall(prompt)))
        tone = len(set(w.lower() for w in TONE_JUDGMENT.findall(prompt))) if deliverable else 0
        judgment = deliverable
        judgment += _saturating(inclusions, 6, 24)
        judgment += _saturating(edge_cases, 9, 36)
        judgment += _saturating(tone, 4, 8)
        signals["judgment"] = [f"deliverable={deliverable:g}", f"inclusions={inclusions}", f"edge_cases={edge_cases}", f"tone_signals={tone}"]

        values = {
            "reasoning": reasoning,
            "constraints": constraints,
            "context": context,
            "artifacts": artifacts,
            "computation": computation,
            "task_depth": task_depth,
            "risk": risk,
            "judgment": judgment,
        }
        components = {name: round(max(0.0, min(100.0, value)), 2) for name, value in values.items()}
        final = self._aggregate(components)
        final = round(max(0.0, min(100.0, final)), 2)
        return ComplexityResultV2(
            components=components,
            final_score=final,
            difficulty=self.policy.active_thresholds.difficulty(final),
            estimated_tokens=token_count,
            signal_counts={
                "rule_statements": rules,
                "substantive_constraints": substantive,
                "computation_operations": len(operations),
                "stages": len(stages),
                "output_fields": len(output_fields),
                "files": file_count,
                "images": image_count,
                "stakes_terms": len(stakes),
                "edge_cases": edge_cases,
            },
            signals=signals,
            aggregation_exponent=self.policy.aggregation_exponent,
        )
