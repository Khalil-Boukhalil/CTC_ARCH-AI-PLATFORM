"""Structured artifact specification.

The language model *describes* an artifact as JSON; this module validates that
description before trusted server-side code renders it. Nothing supplied by the
model is executed, dereferenced as a path, or used as a filename verbatim.

Limits are deliberately conservative for V1 and are the single place to tune
size/complexity ceilings.
"""
from __future__ import annotations

import re
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ----------------------------------------------------------------- limits
LIMITS = {
    "title_chars": 200,
    "text_chars": 4000,          # any single paragraph / cell / bullet
    "docx_blocks": 300,
    "docx_list_items": 100,
    "table_rows": 500,
    "table_columns": 30,
    "xlsx_sheets": 12,
    "xlsx_rows": 2000,
    "xlsx_columns": 40,
    "pptx_slides": 40,
    "pptx_bullets_per_slide": 10,
    "pptx_bullet_chars": 220,
    "spec_json_bytes": 600_000,
}

SHEET_NAME = re.compile(r"^[^\[\]\*\?/\\:]{1,31}$")
# Formulas: arithmetic and a whitelist of pure spreadsheet functions on
# cell/range references. No external links, no volatile network/system calls.
FORMULA_ALLOWED_FUNCTIONS = {"SUM", "AVERAGE", "MIN", "MAX", "COUNT", "ROUND", "IF", "ABS", "COUNTA", "PRODUCT"}
FORMULA_TOKEN = re.compile(
    r"^=(?:[A-Z]{1,3}\d{1,5}(?::[A-Z]{1,3}\d{1,5})?|\d+(?:\.\d+)?|[A-Z]+\(|[()+\-*/,%<>=&\s]|\"[^\"]{0,80}\")+$"
)
FORMULA_FUNCTION = re.compile(r"([A-Z][A-Z0-9_.]*)\(")

NUMBER_FORMATS = {
    "general": "General",
    "integer": "#,##0",
    "decimal": "#,##0.00",
    "currency": "#,##0.00",
    "percent": "0.0%",
    "date": "yyyy-mm-dd",
    "text": "@",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Text = Annotated[str, Field(max_length=LIMITS["text_chars"])]
Title = Annotated[str, Field(min_length=1, max_length=LIMITS["title_chars"])]


# ----------------------------------------------------------------- shared table
class Table(StrictModel):
    headers: list[Text] = Field(min_length=1, max_length=LIMITS["table_columns"])
    rows: list[list[Union[Text, float, int, None]]] = Field(default_factory=list, max_length=LIMITS["table_rows"])
    caption: Text | None = None
    emphasize_last_row: bool = False

    @model_validator(mode="after")
    def _rectangular(self) -> "Table":
        width = len(self.headers)
        for index, row in enumerate(self.rows):
            if len(row) != width:
                raise ValueError(f"table row {index} has {len(row)} cells, expected {width}")
        return self


# ----------------------------------------------------------------- DOCX
class Heading(StrictModel):
    type: Literal["heading"]
    text: Title
    level: int = Field(default=1, ge=1, le=3)


class Paragraph(StrictModel):
    type: Literal["paragraph"]
    text: Text
    style: Literal["normal", "quote", "emphasis", "callout"] = "normal"


class Caption(StrictModel):
    type: Literal["caption"]
    text: Text


class BulletList(StrictModel):
    type: Literal["bullets"]
    items: list[Text] = Field(min_length=1, max_length=LIMITS["docx_list_items"])


class NumberedList(StrictModel):
    type: Literal["numbered"]
    items: list[Text] = Field(min_length=1, max_length=LIMITS["docx_list_items"])


class TableBlock(StrictModel):
    type: Literal["table"]
    table: Table


class PageBreak(StrictModel):
    type: Literal["page_break"]


DocxBlock = Annotated[
    Union[Heading, Paragraph, Caption, BulletList, NumberedList, TableBlock, PageBreak],
    Field(discriminator="type"),
]


class DocxSpec(StrictModel):
    artifact_type: Literal["docx"]
    title: Title
    subtitle: Text | None = None
    author: Text | None = None
    company: Text | None = None
    project: Text | None = None
    document_date: Text | None = None
    status: Text | None = None
    version: Text | None = None
    cover: bool = True
    header: Text | None = None
    footer: Text | None = None
    blocks: list[DocxBlock] = Field(min_length=1, max_length=LIMITS["docx_blocks"])


# ----------------------------------------------------------------- XLSX
class Column(StrictModel):
    header: Text
    format: Literal["general", "integer", "decimal", "currency", "percent", "date", "text"] = "general"
    width: float | None = Field(default=None, ge=4, le=80)
    alignment: Literal["auto", "left", "center", "right"] = "auto"
    currency_code: Literal["USD", "EUR", "GBP", "AED", "SAR", "QAR", "LBP"] = "USD"


class Cell(StrictModel):
    """A cell that is either a literal value or a whitelisted formula."""
    value: Union[Text, float, int, None] = None
    formula: str | None = Field(default=None, max_length=300)

    @field_validator("formula")
    @classmethod
    def _safe_formula(cls, formula: str | None) -> str | None:
        if formula is None:
            return None
        candidate = formula.strip().upper()
        if not candidate.startswith("="):
            candidate = "=" + candidate
        if not FORMULA_TOKEN.match(candidate):
            raise ValueError("formula contains unsupported tokens")
        functions = set(FORMULA_FUNCTION.findall(candidate))
        illegal = functions - FORMULA_ALLOWED_FUNCTIONS
        if illegal:
            raise ValueError(f"formula uses non-whitelisted functions: {sorted(illegal)}")
        return candidate


SheetValue = Union[Cell, Text, float, int, None]
TOTAL_LABEL = re.compile(r"^\s*(?:grand\s+|sub\s*|overall\s+)?(?:total|totals|sum)\s*:?\s*$", re.IGNORECASE)


def _is_total_row(row: list) -> bool:
    """A row whose only text is a total label and whose other cells are empty or formulas."""
    labels = [value for value in row if isinstance(value, str) and value.strip()]
    if len(labels) != 1 or not TOTAL_LABEL.match(labels[0]):
        return False
    return all(
        value is None
        or (isinstance(value, (int, float)) and not isinstance(value, bool))
        or (isinstance(value, Cell) and (value.formula is not None or isinstance(value.value, (int, float)) or value.value is None))
        or (isinstance(value, str) and (value.strip() == "" or TOTAL_LABEL.match(value)))
        for value in row
    )


class ConditionalFormat(StrictModel):
    column: Text
    operator: Literal["greaterThan", "greaterThanOrEqual", "lessThan", "lessThanOrEqual", "equal", "notEqual"]
    value: float
    style: Literal["positive", "warning", "negative"] = "warning"


class Sheet(StrictModel):
    name: str = Field(min_length=1, max_length=31)
    title: Title | None = None
    subtitle: Text | None = None
    columns: list[Column] = Field(min_length=1, max_length=LIMITS["xlsx_columns"])
    rows: list[list[SheetValue]] = Field(default_factory=list, max_length=LIMITS["xlsx_rows"])
    totals: dict[str, Literal["sum", "average", "min", "max", "count"]] = Field(default_factory=dict)
    freeze_header: bool = True
    as_table: bool = True
    show_title: bool = False
    totals_label: Text = "Total"
    print_landscape: bool = True
    repeat_header: bool = True
    conditional_formats: list[ConditionalFormat] = Field(default_factory=list, max_length=20)

    @field_validator("name")
    @classmethod
    def _sheet_name(cls, name: str) -> str:
        if not SHEET_NAME.match(name):
            raise ValueError("sheet name contains characters Excel does not allow")
        return name

    @model_validator(mode="after")
    def _shape(self) -> "Sheet":
        width = len(self.columns)
        for index, row in enumerate(self.rows):
            if len(row) != width:
                raise ValueError(f"sheet '{self.name}' row {index} has {len(row)} cells, expected {width}")
        headers = {column.header for column in self.columns}
        unknown = set(self.totals) - headers
        if unknown:
            raise ValueError(f"totals reference unknown columns: {sorted(unknown)}")
        unknown_formats = {rule.column for rule in self.conditional_formats} - headers
        if unknown_formats:
            raise ValueError(f"conditional formats reference unknown columns: {sorted(unknown_formats)}")
        # Models sometimes append their own "Grand Total" row inside `rows` AND
        # declare `totals`; the automatic totals row would then sum the model's
        # total again (observed in the first live run: 110,550 became 221,100).
        # When totals are declared, trailing total-label rows are dropped and the
        # server-generated totals row is the single source of truth.
        while self.totals and self.rows and _is_total_row(self.rows[-1]):
            self.rows = self.rows[:-1]
        return self


class XlsxSpec(StrictModel):
    artifact_type: Literal["xlsx"]
    title: Title
    subtitle: Text | None = None
    company: Text | None = None
    sheets: list[Sheet] = Field(min_length=1, max_length=LIMITS["xlsx_sheets"])

    @model_validator(mode="after")
    def _unique_sheets(self) -> "XlsxSpec":
        names = [sheet.name.casefold() for sheet in self.sheets]
        if len(names) != len(set(names)):
            raise ValueError("sheet names must be unique")
        return self


# ----------------------------------------------------------------- PPTX
Bullet = Annotated[str, Field(min_length=1, max_length=LIMITS["pptx_bullet_chars"])]


class TitleSlide(StrictModel):
    type: Literal["title"]
    title: Title
    subtitle: Text | None = None


class SectionSlide(StrictModel):
    type: Literal["section"]
    title: Title
    subtitle: Text | None = None


class BulletSlide(StrictModel):
    type: Literal["bullets"]
    title: Title
    bullets: list[Bullet] = Field(min_length=1, max_length=LIMITS["pptx_bullets_per_slide"])
    notes: Text | None = None


class TwoColumnSlide(StrictModel):
    type: Literal["two_column", "comparison"]
    title: Title
    left_title: Title
    left_items: list[Bullet] = Field(min_length=1, max_length=6)
    right_title: Title
    right_items: list[Bullet] = Field(min_length=1, max_length=6)
    notes: Text | None = None


class Metric(StrictModel):
    label: Annotated[str, Field(min_length=1, max_length=80)]
    value: Annotated[str, Field(min_length=1, max_length=80)]
    detail: Annotated[str, Field(max_length=160)] | None = None


class MetricsSlide(StrictModel):
    type: Literal["metrics"]
    title: Title
    metrics: list[Metric] = Field(min_length=2, max_length=6)
    notes: Text | None = None


class ConclusionSlide(StrictModel):
    type: Literal["conclusion"]
    title: Title
    summary: Text
    actions: list[Bullet] = Field(default_factory=list, max_length=5)
    notes: Text | None = None


class TableSlide(StrictModel):
    type: Literal["table"]
    title: Title
    table: Table
    notes: Text | None = None

    @field_validator("table")
    @classmethod
    def _slide_sized(cls, table: Table) -> Table:
        if len(table.rows) > 12 or len(table.headers) > 8:
            raise ValueError("a slide table must have at most 12 rows and 8 columns")
        return table


Slide = Annotated[
    Union[TitleSlide, SectionSlide, BulletSlide, TwoColumnSlide, MetricsSlide, TableSlide, ConclusionSlide],
    Field(discriminator="type"),
]


class PptxSpec(StrictModel):
    artifact_type: Literal["pptx"]
    title: Title
    slides: list[Slide] = Field(min_length=1, max_length=LIMITS["pptx_slides"])


ArtifactSpec = Annotated[Union[DocxSpec, XlsxSpec, PptxSpec], Field(discriminator="artifact_type")]


class SpecEnvelope(StrictModel):
    """Top-level object the model must return."""
    spec: ArtifactSpec


ARTIFACT_TYPES = ("docx", "xlsx", "pptx")
CONTENT_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
