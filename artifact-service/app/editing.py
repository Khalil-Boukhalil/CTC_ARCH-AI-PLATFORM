"""Validated semantic edits for existing Office files.

The specialist returns declarative operations only.  This module validates
those operations and applies them with python-docx/openpyxl/python-pptx; no
model-supplied code, paths, macros, or shell expressions are executed.
"""
from __future__ import annotations

import io
import re
from typing import Annotated, Any, Literal, Union

from docx import Document
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from pptx import Presentation
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .schema import Cell, FORMULA_ALLOWED_FUNCTIONS, FORMULA_FUNCTION, FORMULA_TOKEN, SHEET_NAME


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RemoveSection(StrictModel):
    op: Literal["remove_section"]
    heading: str = Field(min_length=1, max_length=200)


class ReplaceSection(StrictModel):
    op: Literal["replace_section"]
    heading: str = Field(min_length=1, max_length=200)
    paragraphs: list[str] = Field(min_length=1, max_length=30)


class AddSection(StrictModel):
    op: Literal["add_section"]
    heading: str = Field(min_length=1, max_length=200)
    paragraphs: list[str] = Field(min_length=1, max_length=30)


class ReplaceText(StrictModel):
    op: Literal["replace_text"]
    find: str = Field(min_length=1, max_length=500)
    replace: str = Field(max_length=4000)


class UpdateTableCell(StrictModel):
    op: Literal["update_table_cell"]
    table: int = Field(ge=1, le=100)
    row: int = Field(ge=1, le=1000)
    column: int = Field(ge=1, le=100)
    value: str = Field(max_length=4000)


DocxOperation = Annotated[Union[RemoveSection, ReplaceSection, AddSection, ReplaceText, UpdateTableCell], Field(discriminator="op")]


class SetCell(StrictModel):
    op: Literal["set_cell"]
    sheet: str = Field(min_length=1, max_length=31)
    cell: str = Field(pattern=r"^[A-Z]{1,3}[1-9]\d{0,4}$")
    value: Union[str, float, int, None] = None
    formula: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def validate_value(self):
        if self.formula is not None:
            self.formula = Cell(formula=self.formula).formula
        return self


class MultiplyRange(StrictModel):
    op: Literal["multiply_range"]
    sheet: str = Field(min_length=1, max_length=31)
    range: str = Field(pattern=r"^[A-Z]{1,3}[1-9]\d{0,4}:[A-Z]{1,3}[1-9]\d{0,4}$")
    factor: float = Field(gt=0, le=100)


class InsertRow(StrictModel):
    op: Literal["insert_row"]
    sheet: str = Field(min_length=1, max_length=31)
    row: int = Field(ge=1, le=10000)
    values: list[Union[str, float, int, None]] = Field(max_length=100)


class DeleteRow(StrictModel):
    op: Literal["delete_row"]
    sheet: str = Field(min_length=1, max_length=31)
    row: int = Field(ge=1, le=10000)


class AddSheet(StrictModel):
    op: Literal["add_sheet"]
    sheet: str = Field(min_length=1, max_length=31)
    rows: list[list[Union[str, float, int, None]]] = Field(default_factory=list, max_length=500)

    @field_validator("sheet")
    @classmethod
    def valid_name(cls, value):
        if not SHEET_NAME.match(value):
            raise ValueError("invalid Excel sheet name")
        return value


class RemoveSheet(StrictModel):
    op: Literal["remove_sheet"]
    sheet: str = Field(min_length=1, max_length=31)


XlsxOperation = Annotated[Union[SetCell, MultiplyRange, InsertRow, DeleteRow, AddSheet, RemoveSheet], Field(discriminator="op")]


class RemoveSlide(StrictModel):
    op: Literal["remove_slide"]
    slide: int = Field(ge=1, le=100)


class ReplaceSlideText(StrictModel):
    op: Literal["replace_text"]
    slide: int = Field(ge=1, le=100)
    find: str = Field(min_length=1, max_length=500)
    replace: str = Field(max_length=4000)


class AddSlide(StrictModel):
    op: Literal["add_slide"]
    position: int | None = Field(default=None, ge=1, le=100)
    title: str = Field(min_length=1, max_length=200)
    bullets: list[str] = Field(default_factory=list, max_length=10)


PptxOperation = Annotated[Union[RemoveSlide, ReplaceSlideText, AddSlide], Field(discriminator="op")]


class EditPlan(StrictModel):
    artifact_type: Literal["docx", "xlsx", "pptx"]
    operations: list[dict[str, Any]] = Field(min_length=1, max_length=30)

    def typed_operations(self):
        adapters = {"docx": DocxOperation, "xlsx": XlsxOperation, "pptx": PptxOperation}
        from pydantic import TypeAdapter
        adapter = TypeAdapter(adapters[self.artifact_type])
        return [adapter.validate_python(operation) for operation in self.operations]


def inspect_artifact(content: bytes, artifact_type: str) -> dict:
    """Bounded structural inventory supplied to the planner."""
    if artifact_type == "docx":
        document = Document(io.BytesIO(content))
        return {
            "paragraphs": [{"index": i + 1, "style": p.style.name, "text": p.text[:1000]}
                           for i, p in enumerate(document.paragraphs[:300]) if p.text.strip()],
            "tables": [{"index": i + 1, "rows": len(t.rows), "columns": len(t.columns),
                        "sample": [[c.text[:200] for c in row.cells] for row in t.rows[:8]]}
                       for i, t in enumerate(document.tables[:30])],
        }
    if artifact_type == "xlsx":
        workbook = load_workbook(io.BytesIO(content), data_only=False, read_only=False)
        return {"sheets": [{
            "name": ws.title, "max_row": ws.max_row, "max_column": ws.max_column,
            "cells": [[ws.cell(r, c).value for c in range(1, min(ws.max_column, 30) + 1)]
                      for r in range(1, min(ws.max_row, 150) + 1)],
        } for ws in workbook.worksheets[:12]]}
    presentation = Presentation(io.BytesIO(content))
    return {"slides": [{"number": i + 1, "texts": [shape.text[:1500] for shape in slide.shapes
                                                       if getattr(shape, "has_text_frame", False) and shape.text.strip()]}
                       for i, slide in enumerate(list(presentation.slides)[:40])]}


def _heading_level(paragraph: Paragraph) -> int | None:
    match = re.match(r"Heading\s+(\d+)", paragraph.style.name or "", re.I)
    return int(match.group(1)) if match else None


def _section_elements(document: Document, heading: str):
    target = next((p for p in document.paragraphs if _heading_level(p) and p.text.strip().casefold() == heading.casefold()), None)
    if target is None:
        raise ValueError(f"section not found: {heading}")
    level = _heading_level(target)
    children = list(document.element.body.iterchildren())
    start = children.index(target._p)
    end = len(children)
    for index in range(start + 1, len(children)):
        element = children[index]
        if element.tag.endswith("}p"):
            candidate = Paragraph(element, document)
            candidate_level = _heading_level(candidate)
            if candidate_level and candidate_level <= level:
                end = index
                break
    return children, start, end, target


def edit_docx(content: bytes, operations) -> bytes:
    document = Document(io.BytesIO(content))
    for operation in operations:
        if operation.op in {"remove_section", "replace_section"}:
            children, start, end, target = _section_elements(document, operation.heading)
            parent = document.element.body
            if operation.op == "remove_section":
                for element in children[start:end]:
                    parent.remove(element)
            else:
                for element in children[start + 1:end]:
                    parent.remove(element)
                anchor = target._p
                for text in reversed(operation.paragraphs):
                    paragraph = document.add_paragraph(text)
                    parent.remove(paragraph._p)
                    anchor.addnext(paragraph._p)
        elif operation.op == "add_section":
            document.add_heading(operation.heading, level=1)
            for text in operation.paragraphs:
                document.add_paragraph(text)
        elif operation.op == "replace_text":
            changed = False
            for paragraph in document.paragraphs:
                if operation.find in paragraph.text:
                    paragraph.text = paragraph.text.replace(operation.find, operation.replace)
                    changed = True
            for table in document.tables:
                for row in table.rows:
                    for cell in row.cells:
                        if operation.find in cell.text:
                            cell.text = cell.text.replace(operation.find, operation.replace)
                            changed = True
            if not changed:
                raise ValueError(f"text not found: {operation.find}")
        elif operation.op == "update_table_cell":
            table = document.tables[operation.table - 1]
            table.cell(operation.row - 1, operation.column - 1).text = operation.value
    buffer = io.BytesIO(); document.save(buffer); return buffer.getvalue()


def edit_xlsx(content: bytes, operations) -> bytes:
    workbook = load_workbook(io.BytesIO(content), data_only=False, keep_links=False)
    touched = 0
    for operation in operations:
        if operation.op == "set_cell":
            ws = workbook[operation.sheet]
            ws[operation.cell] = operation.formula if operation.formula is not None else operation.value
            touched += 1
        elif operation.op == "multiply_range":
            ws = workbook[operation.sheet]
            min_col, min_row, max_col, max_row = range_boundaries(operation.range)
            if (max_col - min_col + 1) * (max_row - min_row + 1) > 5000:
                raise ValueError("edit range is too large")
            for row in ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col):
                for cell in row:
                    if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                        cell.value *= operation.factor; touched += 1
        elif operation.op == "insert_row":
            ws = workbook[operation.sheet]; ws.insert_rows(operation.row)
            for column, value in enumerate(operation.values, 1): ws.cell(operation.row, column, value)
            touched += 1
        elif operation.op == "delete_row":
            workbook[operation.sheet].delete_rows(operation.row); touched += 1
        elif operation.op == "add_sheet":
            if operation.sheet in workbook.sheetnames: raise ValueError("sheet already exists")
            ws = workbook.create_sheet(operation.sheet)
            for row in operation.rows: ws.append(row)
            touched += 1
        elif operation.op == "remove_sheet":
            if len(workbook.sheetnames) <= 1: raise ValueError("cannot remove the only sheet")
            workbook.remove(workbook[operation.sheet]); touched += 1
    if touched == 0: raise ValueError("edit changed no cells")
    buffer = io.BytesIO(); workbook.save(buffer); return buffer.getvalue()


def edit_pptx(content: bytes, operations) -> bytes:
    presentation = Presentation(io.BytesIO(content))
    for operation in operations:
        if operation.op == "remove_slide":
            if len(presentation.slides) <= 1: raise ValueError("cannot remove the only slide")
            slide_id = presentation.slides._sldIdLst[operation.slide - 1]
            presentation.part.drop_rel(slide_id.rId)
            del presentation.slides._sldIdLst[operation.slide - 1]
        elif operation.op == "replace_text":
            slide = presentation.slides[operation.slide - 1]; changed = False
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and operation.find in shape.text:
                    shape.text = shape.text.replace(operation.find, operation.replace); changed = True
            if not changed: raise ValueError(f"text not found on slide {operation.slide}")
        elif operation.op == "add_slide":
            layout = presentation.slide_layouts[1] if len(presentation.slide_layouts) > 1 else presentation.slide_layouts[0]
            slide = presentation.slides.add_slide(layout)
            if slide.shapes.title: slide.shapes.title.text = operation.title
            placeholders = [s for s in slide.placeholders if s != slide.shapes.title and getattr(s, "has_text_frame", False)]
            if placeholders:
                frame = placeholders[0].text_frame; frame.clear()
                for index, bullet in enumerate(operation.bullets):
                    paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph(); paragraph.text = bullet
            if operation.position and operation.position <= len(presentation.slides):
                ids = presentation.slides._sldIdLst
                moved = ids[-1]; del ids[-1]; ids.insert(operation.position - 1, moved)
    buffer = io.BytesIO(); presentation.save(buffer); return buffer.getvalue()


def apply_edit(content: bytes, plan: EditPlan) -> bytes:
    operations = plan.typed_operations()
    if plan.artifact_type == "docx": return edit_docx(content, operations)
    if plan.artifact_type == "xlsx": return edit_xlsx(content, operations)
    return edit_pptx(content, operations)
