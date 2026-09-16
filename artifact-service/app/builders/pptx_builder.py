"""Render a validated PptxSpec to a real .pptx with python-pptx."""
from __future__ import annotations

import io

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

from ..schema import PptxSpec, Table

BRAND = RGBColor(0x1F, 0x3A, 0x5F)
MUTED = RGBColor(0x59, 0x63, 0x6E)
ACCENT = RGBColor(0xE8, 0xEE, 0xF5)
LAYOUT_TITLE, LAYOUT_CONTENT, LAYOUT_SECTION, LAYOUT_TITLE_ONLY = 0, 1, 2, 5


def _style_title(shape, size: int = 32) -> None:
    for paragraph in shape.text_frame.paragraphs:
        for run in paragraph.runs:
            run.font.size = Pt(size)
            run.font.bold = True
            run.font.color.rgb = BRAND


def _add_notes(slide, notes: str | None) -> None:
    if notes:
        slide.notes_slide.notes_text_frame.text = notes


def _title_slide(presentation, title: str, subtitle: str | None, section: bool = False) -> None:
    slide = presentation.slides.add_slide(presentation.slide_layouts[LAYOUT_SECTION if section else LAYOUT_TITLE])
    slide.shapes.title.text = title
    _style_title(slide.shapes.title, 30 if section else 36)
    if len(slide.placeholders) > 1:
        placeholder = slide.placeholders[1]
        placeholder.text = subtitle or ("" if section else "CTC ARCH AI")
        for paragraph in placeholder.text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(18)
                run.font.color.rgb = MUTED


def _bullet_slide(presentation, title: str, bullets: list[str], notes: str | None) -> None:
    slide = presentation.slides.add_slide(presentation.slide_layouts[LAYOUT_CONTENT])
    slide.shapes.title.text = title
    _style_title(slide.shapes.title, 28)
    body = slide.placeholders[1].text_frame
    body.clear()
    body.word_wrap = True
    size = 20 if len(bullets) <= 5 else 16
    for index, bullet in enumerate(bullets):
        paragraph = body.paragraphs[0] if index == 0 else body.add_paragraph()
        paragraph.text = bullet
        paragraph.level = 0
        for run in paragraph.runs:
            run.font.size = Pt(size)
    _add_notes(slide, notes)


def _table_slide(presentation, title: str, table: Table, notes: str | None) -> None:
    slide = presentation.slides.add_slide(presentation.slide_layouts[LAYOUT_TITLE_ONLY])
    slide.shapes.title.text = title
    _style_title(slide.shapes.title, 28)
    rows, columns = len(table.rows) + 1, len(table.headers)
    left, top = Inches(0.5), Inches(1.6)
    width = presentation.slide_width - Inches(1.0)
    height = Inches(0.4) * rows
    shape = slide.shapes.add_table(rows, columns, left, top, width, height)
    grid = shape.table
    for column_index, header in enumerate(table.headers):
        cell = grid.cell(0, column_index)
        cell.text = str(header)
        cell.fill.solid()
        cell.fill.fore_color.rgb = BRAND
        for paragraph in cell.text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.bold = True
                run.font.size = Pt(14)
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for row_index, row in enumerate(table.rows, start=1):
        for column_index, value in enumerate(row):
            cell = grid.cell(row_index, column_index)
            if isinstance(value, float):
                cell.text = f"{value:,.2f}"
            elif isinstance(value, int) and not isinstance(value, bool):
                cell.text = f"{value:,}"
            else:
                cell.text = "" if value is None else str(value)
            cell.fill.solid()
            cell.fill.fore_color.rgb = ACCENT if row_index % 2 else RGBColor(0xFF, 0xFF, 0xFF)
            for paragraph in cell.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(12)
    if table.caption:
        box = slide.shapes.add_textbox(left, top + height + Inches(0.2), width, Inches(0.4))
        box.text_frame.text = table.caption
        for run in box.text_frame.paragraphs[0].runs:
            run.font.size = Pt(11)
            run.font.italic = True
            run.font.color.rgb = MUTED
    _add_notes(slide, notes)


def build_pptx(spec: PptxSpec) -> bytes:
    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    presentation.core_properties.title = spec.title[:255]
    presentation.core_properties.author = "CTC ARCH AI"
    for slide in spec.slides:
        if slide.type == "title":
            _title_slide(presentation, slide.title, slide.subtitle)
        elif slide.type == "section":
            _title_slide(presentation, slide.title, slide.subtitle, section=True)
        elif slide.type == "bullets":
            _bullet_slide(presentation, slide.title, slide.bullets, slide.notes)
        elif slide.type == "table":
            _table_slide(presentation, slide.title, slide.table, slide.notes)
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()
