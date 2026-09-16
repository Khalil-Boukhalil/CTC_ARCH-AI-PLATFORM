"""Render a validated DocxSpec to a real .docx with python-docx."""
from __future__ import annotations

import io
from datetime import date

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from ..schema import DocxSpec, Table

BRAND = RGBColor(0x1F, 0x3A, 0x5F)
MUTED = RGBColor(0x59, 0x63, 0x6E)


def _set_base_style(document: Document) -> None:
    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    for level, size in ((1, 16), (2, 13), (3, 11.5)):
        style = document.styles[f"Heading {level}"]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = BRAND


def _add_table(document: Document, table: Table) -> None:
    rows = len(table.rows) + 1
    columns = len(table.headers)
    word_table = document.add_table(rows=rows, cols=columns)
    word_table.style = "Light Grid Accent 1"
    word_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for index, header in enumerate(table.headers):
        cell = word_table.cell(0, index)
        cell.text = str(header)
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                run.font.bold = True
    for row_index, row in enumerate(table.rows, start=1):
        for column_index, value in enumerate(row):
            cell = word_table.cell(row_index, column_index)
            if isinstance(value, float):
                cell.text = f"{value:,.2f}"
                cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
            elif isinstance(value, int) and not isinstance(value, bool):
                cell.text = f"{value:,}"
                cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
            else:
                cell.text = "" if value is None else str(value)
    if table.caption:
        caption = document.add_paragraph(table.caption)
        caption.runs[0].italic = True
        caption.runs[0].font.color.rgb = MUTED
        caption.runs[0].font.size = Pt(9)


def build_docx(spec: DocxSpec) -> bytes:
    document = Document()
    _set_base_style(document)
    core = document.core_properties
    core.title = spec.title[:255]
    core.author = (spec.author or "CTC ARCH AI")[:255]

    title = document.add_paragraph()
    run = title.add_run(spec.title)
    run.bold = True
    run.font.size = Pt(24)
    run.font.color.rgb = BRAND
    if spec.subtitle:
        subtitle = document.add_paragraph()
        sub_run = subtitle.add_run(spec.subtitle)
        sub_run.font.size = Pt(13)
        sub_run.font.color.rgb = MUTED
    meta = document.add_paragraph()
    meta_run = meta.add_run(f"{spec.author or 'CTC ARCH AI'} · {date.today().isoformat()}")
    meta_run.font.size = Pt(9)
    meta_run.font.color.rgb = MUTED

    for block in spec.blocks:
        kind = block.type
        if kind == "heading":
            document.add_heading(block.text, level=block.level)
        elif kind == "paragraph":
            paragraph = document.add_paragraph(block.text)
            if block.style == "quote":
                paragraph.style = document.styles["Intense Quote"]
            elif block.style == "emphasis":
                for run in paragraph.runs:
                    run.italic = True
        elif kind == "bullets":
            for item in block.items:
                document.add_paragraph(item, style="List Bullet")
        elif kind == "numbered":
            for item in block.items:
                document.add_paragraph(item, style="List Number")
        elif kind == "table":
            _add_table(document, block.table)
            document.add_paragraph()
        elif kind == "page_break":
            document.add_page_break()

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
