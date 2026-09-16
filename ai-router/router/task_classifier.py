from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Modality, TaskCategory


@dataclass(frozen=True)
class TaskClassification:
    category: TaskCategory
    confidence: float
    signals: tuple[str, ...]


RULES: tuple[tuple[TaskCategory, tuple[str, ...]], ...] = (
    (TaskCategory.ARTIFACT_EDITING, (
        r"\b(edit|modify|update|revise)\b.{0,50}\b(word|docx|excel|xlsx|workbook|spreadsheet|artifact)\b",
    )),
    (TaskCategory.DOCUMENT_GENERATION, (
        r"\b(create|generate|produce|build)\b.{0,50}\b(word|docx|workbook|xlsx|spreadsheet|document)\b",
    )),
    (TaskCategory.CODING_AUTOMATION, (
        r"\b(code|coding|debug|refactor|algorithm|api|python|javascript|typescript|sql|dockerfile)\b",
        r"\b(?:define|defining|write|implement)\b.{0,35}\b(function|class)\b",
        r"\b(automation|script|stack trace|unit test)\b",
    )),
    (TaskCategory.ESTIMATING_QS, (
        r"\b(boq|bill of quantities|quantity survey|estimating|cost plan|valuation)\b",
        r"\b(retention|provisional sum|certificate|rate difference|contract sum)\b",
        r"(?:\bUSD\b|[$€£]).{0,80}\b(subtotal|contingency|discount|bid|cost|total)\b",
        r"\b(measure|quantity|floor finish)\b.{0,160}\b(area|waste|rate|order)\b",
    )),
    (TaskCategory.EXCEL_DATA, (
        r"\b(excel|xlsx|spreadsheet|csv|workbook|worksheet|pivot|formula)\b",
        r"\b(rows?|columns?|cells?|tabular|table)\b.{0,40}\b(aggregate|calculate|analy[sz]e|transform)\b",
    )),
    (TaskCategory.DOCUMENT_ANALYSIS, (
        r"\b(attached|document|report|minutes|invoice|tender notes|change request)\b.{0,50}\b(read|extract|analy[sz]e|evaluate|review)\b",
        r"\b(read|extract|analy[sz]e|evaluate|review)\b.{0,50}\b(attached|document|report|minutes|invoice)\b",
    )),
    (TaskCategory.ARCHITECTURE_DESIGN, (
        r"\b(architecture|architectural|design option|concept narrative|area schedule|adjacency|space planning|floor plan)\b",
        r"\b(daylight|workstations?|reception|meeting rooms?)\b",
    )),
    (TaskCategory.CONSTRUCTION, (
        r"\b(construction|site|concrete|masonry|slab|wall|crane|pallet|programme|foundation|framing)\b",
        r"\b(critical path|activity|delivery plan|blocks?)\b",
    )),
    (TaskCategory.COMPLEX_REASONING, (
        r"\b(reason|deduce|infer|logic|exactly one|contradiction|decision tree)\b",
        r"\b(allocate|schedule|constraint|before|after)\b.{0,60}\b(minimi[sz]e|must|cannot|only)\b",
        r"\bAll\b.{0,50}\b(?:are|is)\b.{0,50}\bReturn JSON\b",
    )),
    (TaskCategory.PROFESSIONAL_WRITING, (
        r"\b(draft|write|rewrite|rephrase|proofread|compose)\b.{0,60}\b(email|announcement|update|clarification|message|narrative)\b",
        r"\b(professional|tone|concise|executive update)\b",
        r"\b(rewrite|prepare|draft)\b.{0,50}\b(professionally|executive|update|clarification)\b",
    )),
)
COMPILED = tuple(
    (category, tuple(re.compile(pattern, re.I) for pattern in patterns))
    for category, patterns in RULES
)


def classify_task(
    prompt: str,
    *,
    modality: Modality = Modality.TEXT,
    input_files: tuple[str, ...] = (),
) -> TaskClassification:
    if modality == Modality.IMAGE_ANALYSIS:
        return TaskClassification(TaskCategory.VISION, 0.99, ("image input",))
    if re.search(
        r"\b(?:draft|write|rewrite|prepare|compose)\b.{0,80}"
        r"\b(?:email|announcement|executive update|clarification|message|narrative)\b",
        prompt,
        re.I,
    ):
        return TaskClassification(
            TaskCategory.PROFESSIONAL_WRITING, 0.94, ("explicit writing deliverable",)
        )

    file_text = " ".join(input_files).casefold()
    if re.search(r"\.(xlsx?|csv|tsv)\b", file_text):
        return TaskClassification(TaskCategory.EXCEL_DATA, 0.96, ("structured file",))
    if input_files and re.search(r"\.(docx?|pdf|txt)\b", file_text):
        return TaskClassification(TaskCategory.DOCUMENT_ANALYSIS, 0.94, ("document file",))

    matches: list[tuple[int, int, TaskCategory, tuple[str, ...]]] = []
    for order, (category, patterns) in enumerate(COMPILED):
        signals = tuple(pattern.pattern for pattern in patterns if pattern.search(prompt))
        if signals:
            matches.append((len(signals), -order, category, signals))
    if not matches:
        return TaskClassification(TaskCategory.GENERAL, 0.58, ())
    count, _, category, signals = max(matches)
    confidence = min(0.96, 0.72 + 0.12 * count)
    return TaskClassification(category, confidence, signals)
