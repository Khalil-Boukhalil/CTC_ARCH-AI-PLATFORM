"""Professional, reusable DOCX renderer for validated artifact specs."""
from __future__ import annotations

import io
from datetime import date

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from ..schema import DocxSpec, Table

BRAND = RGBColor(0x1F, 0x3A, 0x5F)
ACCENT = "DCE6F1"
ALT_ROW = "F4F7FA"
MUTED = RGBColor(0x59, 0x63, 0x6E)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BLACK = RGBColor(0x00, 0x00, 0x00)


def _shade(cell, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = properties.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        properties.append(shading)
    shading.set(qn("w:fill"), fill)


def _set_repeat_table_header(row) -> None:
    properties = row._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    properties.append(repeat)


def _set_cell_borders(cell) -> None:
    properties = cell._tc.get_or_add_tcPr()
    borders = properties.find(qn("w:tcBorders"))
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        properties.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        border = borders.find(qn(f"w:{edge}"))
        if border is None:
            border = OxmlElement(f"w:{edge}")
            borders.append(border)
        border.set(qn("w:val"), "single")
        border.set(qn("w:sz"), "4")
        border.set(qn("w:color"), "D9D9D9")


def _remove_paragraph_borders(paragraph_or_style) -> None:
    element = getattr(paragraph_or_style, "_element", None)
    if element is None:
        element = getattr(paragraph_or_style, "element")
    properties = element.get_or_add_pPr()
    borders = properties.find(qn("w:pBdr"))
    if borders is not None:
        properties.remove(borders)


def _page_number(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraph.add_run("Page ")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    paragraph._p.append(field)


def _configure_document(document: Document, spec: DocxSpec) -> None:
    section = document.sections[0]
    section.top_margin = Inches(0.78)
    section.bottom_margin = Inches(0.72)
    section.left_margin = Inches(0.82)
    section.right_margin = Inches(0.82)
    section.header_distance = Inches(0.3)
    section.footer_distance = Inches(0.3)

    normal = document.styles["Normal"]
    normal.font.name = "Aptos"
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(7)
    normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
    normal.paragraph_format.line_spacing = 1.12
    for level, size, before, after in ((1, 18, 16, 7), (2, 14, 12, 5), (3, 11.5, 9, 3)):
        style = document.styles[f"Heading {level}"]
        style.font.name = "Aptos Display"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = BLACK
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True

    header = section.header.paragraphs[0]
    header.text = spec.header or spec.company or "CTC ARCH"
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    for run in header.runs:
        run.font.color.rgb = MUTED
        run.font.size = Pt(8)
    title_style = document.styles["Title"]
    title_style.font.name = "Aptos Display"
    title_style.font.size = Pt(30)
    title_style.font.bold = True
    title_style.font.color.rgb = BLACK
    _remove_paragraph_borders(title_style)
    footer = section.footer.paragraphs[0]
    footer.add_run((spec.footer or spec.title) + "  |  ")
    _page_number(footer)
    for run in footer.runs:
        run.font.color.rgb = MUTED
        run.font.size = Pt(8)


def _add_cover(document: Document, spec: DocxSpec) -> None:
    document.add_paragraph().paragraph_format.space_after = Pt(70)
    eyebrow = document.add_paragraph((spec.company or "CTC ARCH").upper())
    eyebrow.paragraph_format.space_after = Pt(14)
    for run in eyebrow.runs:
        run.font.size = Pt(10)
        run.font.bold = True
        run.font.color.rgb = MUTED
    title = document.add_paragraph(style="Title")
    _remove_paragraph_borders(title)
    title.paragraph_format.space_after = Pt(10)
    run = title.add_run(spec.title)
    run.bold = True
    run.font.name = "Aptos Display"
    run.font.size = Pt(30)
    run.font.color.rgb = BLACK
    if spec.subtitle:
        subtitle = document.add_paragraph(spec.subtitle)
        subtitle.paragraph_format.space_after = Pt(30)
        for run in subtitle.runs:
            run.font.size = Pt(15)
            run.font.color.rgb = MUTED
    metadata = [
        ("Project", spec.project), ("Prepared by", spec.author or "CTC ARCH AI"),
        ("Date", spec.document_date or date.today().isoformat()), ("Status", spec.status),
        ("Version", spec.version),
    ]
    metadata = [(label, value) for label, value in metadata if value]
    if metadata:
        table = document.add_table(rows=len(metadata), cols=2)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.autofit = False
        for index, (label, value) in enumerate(metadata):
            table.cell(index, 0).width = Inches(1.35)
            table.cell(index, 0).text = label
            table.cell(index, 1).text = str(value)
            for run in table.cell(index, 0).paragraphs[0].runs:
                run.font.bold = True
                run.font.color.rgb = BRAND
            for cell in table.rows[index].cells:
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                _set_cell_borders(cell)
    document.add_page_break()


def _add_table(document: Document, table: Table) -> None:
    if table.caption:
        caption = document.add_paragraph(table.caption, style="Caption")
        caption.paragraph_format.keep_with_next = True
        for run in caption.runs:
            run.font.bold = True
            run.font.color.rgb = BRAND
    word_table = document.add_table(rows=len(table.rows) + 1, cols=len(table.headers))
    word_table.style = "Table Grid"
    word_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_repeat_table_header(word_table.rows[0])
    for index, header in enumerate(table.headers):
        cell = word_table.cell(0, index)
        _set_cell_borders(cell)
        cell.text = str(header)
        _shade(cell, "1F3A5F")
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        for paragraph in cell.paragraphs:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for run in paragraph.runs:
                run.font.bold = True
                run.font.color.rgb = WHITE
                run.font.size = Pt(9)
    for row_index, row in enumerate(table.rows, start=1):
        for column_index, value in enumerate(row):
            cell = word_table.cell(row_index, column_index)
            _set_cell_borders(cell)
            if row_index % 2 == 0:
                _shade(cell, ALT_ROW)
            if table.emphasize_last_row and row_index == len(table.rows):
                _shade(cell, ACCENT)
            cell.text = "" if value is None else (f"{value:,.2f}" if isinstance(value, float) else f"{value:,}" if isinstance(value, int) and not isinstance(value, bool) else str(value))
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(2)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            for run in paragraph.runs:
                run.font.size = Pt(9)
                run.font.bold = bool(table.emphasize_last_row and row_index == len(table.rows))


def build_docx(spec: DocxSpec) -> bytes:
    document = Document()
    _configure_document(document, spec)
    document.core_properties.title = spec.title[:255]
    document.core_properties.author = (spec.author or "CTC ARCH AI")[:255]
    document.core_properties.subject = (spec.subtitle or spec.project or "")[:255]
    if spec.cover:
        _add_cover(document, spec)
    else:
        document.add_heading(spec.title, level=0)
        if spec.subtitle:
            document.add_paragraph(spec.subtitle, style="Subtitle")
    for block in spec.blocks:
        if block.type == "heading":
            document.add_heading(block.text, level=block.level)
        elif block.type == "paragraph":
            paragraph = document.add_paragraph(block.text)
            if block.style == "quote":
                paragraph.style = document.styles["Intense Quote"]
            elif block.style == "emphasis":
                for run in paragraph.runs:
                    run.italic = True
            elif block.style == "callout":
                paragraph.paragraph_format.left_indent = Inches(0.2)
                paragraph.paragraph_format.right_indent = Inches(0.2)
                for run in paragraph.runs:
                    run.font.bold = True
                    run.font.color.rgb = BRAND
        elif block.type == "caption":
            paragraph = document.add_paragraph(block.text, style="Caption")
            for run in paragraph.runs:
                run.font.color.rgb = MUTED
        elif block.type == "bullets":
            for item in block.items:
                document.add_paragraph(item, style="List Bullet").paragraph_format.space_after = Pt(3)
        elif block.type == "numbered":
            for item in block.items:
                document.add_paragraph(item, style="List Number").paragraph_format.space_after = Pt(3)
        elif block.type == "table":
            _add_table(document, block.table)
            document.add_paragraph()
        elif block.type == "page_break":
            document.add_page_break()
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
