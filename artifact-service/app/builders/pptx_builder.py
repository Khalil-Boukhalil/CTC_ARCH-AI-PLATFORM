"""Semantic 16:9 presentation renderer with reusable professional layouts."""
from __future__ import annotations

import io

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from ..schema import PptxSpec, Table

NAVY = RGBColor(0x1F, 0x3A, 0x5F)
BLUE = RGBColor(0x2F, 0x75, 0xB5)
PALE = RGBColor(0xE8, 0xEE, 0xF5)
LIGHT = RGBColor(0xF5, 0xF7, 0xFA)
MUTED = RGBColor(0x59, 0x63, 0x6E)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
DARK = RGBColor(0x20, 0x29, 0x35)
BLANK_LAYOUT = 6


def _box(slide, left, top, width, height, *, fill=WHITE, line=None, radius=True):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    shape.line.color.rgb = line or fill
    return shape


def _text(slide, text, left, top, width, height, *, size=18, color=DARK, bold=False, align=PP_ALIGN.LEFT, margin=0.05):
    shape = slide.shapes.add_textbox(left, top, width, height)
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = Inches(margin)
    frame.margin_top = frame.margin_bottom = Inches(margin)
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = frame.paragraphs[0]
    paragraph.text = str(text)
    paragraph.alignment = align
    for run in paragraph.runs:
        run.font.name = "Aptos"
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color
    return shape


def _base_slide(presentation, title: str | None, number: int, *, dark=False):
    slide = presentation.slides.add_slide(presentation.slide_layouts[BLANK_LAYOUT])
    background = slide.background.fill
    background.solid()
    background.fore_color.rgb = NAVY if dark else WHITE
    if title:
        _text(slide, title, Inches(0.65), Inches(0.35), Inches(11.8), Inches(0.65), size=26, color=WHITE if dark else NAVY, bold=True)
        accent = _box(slide, Inches(0.65), Inches(1.08), Inches(1.0), Inches(0.06), fill=BLUE, radius=False)
        accent.line.fill.background()
    if number:
        _text(slide, f"CTC ARCH  |  {number:02d}", Inches(10.9), Inches(7.05), Inches(1.8), Inches(0.25), size=8, color=RGBColor(0xB5, 0xBF, 0xCB) if dark else MUTED, align=PP_ALIGN.RIGHT)
    return slide


def _add_notes(slide, notes: str | None) -> None:
    if notes:
        slide.notes_slide.notes_text_frame.text = notes


def _add_bullets(slide, items: list[str], left, top, width, height, *, color=DARK):
    frame = slide.shapes.add_textbox(left, top, width, height).text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = Inches(0.08)
    frame.margin_right = Inches(0.08)
    total_chars = sum(len(item) for item in items)
    size = 20 if len(items) <= 4 and total_chars < 320 else 17 if total_chars < 700 else 14
    for index, item in enumerate(items):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = item
        paragraph.level = 0
        paragraph.space_after = Pt(10 if size >= 17 else 5)
        paragraph.line_spacing = 1.08
        paragraph.font.name = "Aptos"
        paragraph.font.size = Pt(size)
        paragraph.font.color.rgb = color
        paragraph.text = f"•  {item}"
    return frame


def _title_slide(presentation, slide_spec, number: int, section: bool = False) -> None:
    slide = _base_slide(presentation, None, number, dark=True)
    _box(slide, Inches(0.65), Inches(0.72), Inches(0.12), Inches(5.75), fill=BLUE, radius=False)
    label = "SECTION" if section else "CTC ARCH"
    _text(slide, label, Inches(1.1), Inches(1.15), Inches(3), Inches(0.35), size=11, color=RGBColor(0xBD, 0xD3, 0xE8), bold=True)
    _text(slide, slide_spec.title, Inches(1.05), Inches(1.65), Inches(10.8), Inches(2.0), size=34 if section else 40, color=WHITE, bold=True)
    _text(slide, slide_spec.subtitle or ("Professional presentation" if not section else ""), Inches(1.08), Inches(3.85), Inches(9.6), Inches(0.85), size=18, color=RGBColor(0xD8, 0xE0, 0xE8))


def _bullet_slide(presentation, slide_spec, number: int) -> None:
    slide = _base_slide(presentation, slide_spec.title, number)
    _box(slide, Inches(0.65), Inches(1.4), Inches(0.12), Inches(4.95), fill=BLUE, radius=False)
    _add_bullets(slide, slide_spec.bullets, Inches(1.05), Inches(1.45), Inches(11.25), Inches(4.85))
    _add_notes(slide, slide_spec.notes)


def _two_column_slide(presentation, slide_spec, number: int) -> None:
    slide = _base_slide(presentation, slide_spec.title, number)
    cards = [
        (Inches(0.65), slide_spec.left_title, slide_spec.left_items, BLUE),
        (Inches(6.82), slide_spec.right_title, slide_spec.right_items, NAVY),
    ]
    for left, title, items, accent in cards:
        _box(slide, left, Inches(1.42), Inches(5.82), Inches(4.95), fill=LIGHT, line=PALE)
        _box(slide, left, Inches(1.42), Inches(5.82), Inches(0.12), fill=accent, radius=False)
        _text(slide, title, left + Inches(0.32), Inches(1.72), Inches(5.1), Inches(0.5), size=19, color=NAVY, bold=True)
        _add_bullets(slide, items, left + Inches(0.28), Inches(2.35), Inches(5.2), Inches(3.55), color=DARK)
    _add_notes(slide, slide_spec.notes)


def _metrics_slide(presentation, slide_spec, number: int) -> None:
    slide = _base_slide(presentation, slide_spec.title, number)
    metrics = slide_spec.metrics
    columns = 3 if len(metrics) > 3 else len(metrics)
    rows = (len(metrics) + columns - 1) // columns
    card_w = 11.95 / columns
    card_h = 4.85 / rows
    for index, metric in enumerate(metrics):
        row, col = divmod(index, columns)
        left = 0.65 + col * card_w
        top = 1.42 + row * card_h
        _box(slide, Inches(left), Inches(top), Inches(card_w - 0.22), Inches(card_h - 0.22), fill=LIGHT, line=PALE)
        _text(slide, metric.value, Inches(left + 0.28), Inches(top + 0.34), Inches(card_w - 0.75), Inches(0.75), size=28, color=BLUE, bold=True)
        _text(slide, metric.label, Inches(left + 0.28), Inches(top + 1.12), Inches(card_w - 0.75), Inches(0.42), size=14, color=NAVY, bold=True)
        if metric.detail:
            _text(slide, metric.detail, Inches(left + 0.28), Inches(top + 1.58), Inches(card_w - 0.75), Inches(0.58), size=10, color=MUTED)
    _add_notes(slide, slide_spec.notes)


def _table_slide(presentation, slide_spec, number: int) -> None:
    slide = _base_slide(presentation, slide_spec.title, number)
    table: Table = slide_spec.table
    rows, columns = len(table.rows) + 1, len(table.headers)
    left, top = Inches(0.65), Inches(1.45)
    width = Inches(12.0)
    available = 4.95 if not table.caption else 4.55
    row_height = min(0.48, available / max(rows, 1))
    shape = slide.shapes.add_table(rows, columns, left, top, width, Inches(row_height * rows))
    grid = shape.table
    font_size = 13 if rows <= 7 and columns <= 5 else 10 if rows <= 10 else 8
    for column_index, header in enumerate(table.headers):
        cell = grid.cell(0, column_index)
        cell.text = str(header)
        cell.fill.solid(); cell.fill.fore_color.rgb = NAVY
        cell.margin_left = cell.margin_right = Inches(0.06)
        for paragraph in cell.text_frame.paragraphs:
            paragraph.alignment = PP_ALIGN.CENTER
            for run in paragraph.runs:
                run.font.name = "Aptos"; run.font.bold = True; run.font.size = Pt(font_size); run.font.color.rgb = WHITE
    for row_index, row in enumerate(table.rows, start=1):
        for column_index, value in enumerate(row):
            cell = grid.cell(row_index, column_index)
            cell.text = "" if value is None else (f"{value:,.2f}" if isinstance(value, float) else f"{value:,}" if isinstance(value, int) and not isinstance(value, bool) else str(value))
            cell.fill.solid(); cell.fill.fore_color.rgb = PALE if row_index % 2 else WHITE
            if table.emphasize_last_row and row_index == len(table.rows):
                cell.fill.fore_color.rgb = RGBColor(0xD6, 0xE4, 0xF0)
            cell.margin_left = cell.margin_right = Inches(0.05)
            for paragraph in cell.text_frame.paragraphs:
                paragraph.alignment = PP_ALIGN.RIGHT if isinstance(value, (int, float)) and not isinstance(value, bool) else PP_ALIGN.LEFT
                for run in paragraph.runs:
                    run.font.name = "Aptos"; run.font.size = Pt(font_size); run.font.color.rgb = DARK
                    run.font.bold = bool(table.emphasize_last_row and row_index == len(table.rows))
    if table.caption:
        _text(slide, table.caption, Inches(0.7), Inches(6.25), Inches(11.8), Inches(0.35), size=9, color=MUTED)
    _add_notes(slide, slide_spec.notes)


def _conclusion_slide(presentation, slide_spec, number: int) -> None:
    slide = _base_slide(presentation, slide_spec.title, number, dark=True)
    _text(slide, slide_spec.summary, Inches(0.9), Inches(1.55), Inches(11.4), Inches(1.45), size=24, color=WHITE, bold=True)
    if slide_spec.actions:
        _text(slide, "NEXT ACTIONS", Inches(0.92), Inches(3.25), Inches(3), Inches(0.35), size=11, color=RGBColor(0xBD, 0xD3, 0xE8), bold=True)
        _add_bullets(slide, slide_spec.actions, Inches(0.9), Inches(3.72), Inches(10.8), Inches(2.0), color=WHITE)
    _add_notes(slide, slide_spec.notes)


def build_pptx(spec: PptxSpec) -> bytes:
    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    presentation.core_properties.title = spec.title[:255]
    presentation.core_properties.author = "CTC ARCH AI"
    for number, slide in enumerate(spec.slides, start=1):
        if slide.type == "title":
            _title_slide(presentation, slide, number)
        elif slide.type == "section":
            _title_slide(presentation, slide, number, section=True)
        elif slide.type == "bullets":
            _bullet_slide(presentation, slide, number)
        elif slide.type in {"two_column", "comparison"}:
            _two_column_slide(presentation, slide, number)
        elif slide.type == "metrics":
            _metrics_slide(presentation, slide, number)
        elif slide.type == "table":
            _table_slide(presentation, slide, number)
        elif slide.type == "conclusion":
            _conclusion_slide(presentation, slide, number)
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()
