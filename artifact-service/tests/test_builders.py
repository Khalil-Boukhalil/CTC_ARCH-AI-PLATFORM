"""Generated files must be real, re-openable Office documents."""
import io
import zipfile

from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from app.builders import build
from app.schema import SpecEnvelope

DOCX = {"spec": {"artifact_type": "docx", "title": "Weekly Progress Report", "subtitle": "Cedar Grove (synthetic)", "author": "Site team", "blocks": [
    {"type": "heading", "text": "Status", "level": 1},
    {"type": "paragraph", "text": "Planned 62%, actual 57%: five percentage points behind."},
    {"type": "bullets", "items": ["Block delivery delayed", "Additional masonry crew from 14 August"]},
    {"type": "numbered", "items": ["Confirm crew", "Re-baseline programme"]},
    {"type": "table", "table": {"headers": ["Package", "Planned", "Actual"], "rows": [["Substructure", 100, 100], ["Superstructure", 62.5, 57.0]], "caption": "Progress by package"}},
    {"type": "page_break"},
    {"type": "heading", "text": "Next steps", "level": 2},
    {"type": "paragraph", "text": "Recovery plan under review.", "style": "emphasis"},
]}}

XLSX = {"spec": {"artifact_type": "xlsx", "title": "BOQ Estimate", "sheets": [
    {"name": "BOQ", "columns": [
        {"header": "Item", "format": "text", "width": 12}, {"header": "Description", "format": "text", "width": 40},
        {"header": "Unit", "format": "text"}, {"header": "Quantity", "format": "decimal"},
        {"header": "Rate", "format": "currency"}, {"header": "Amount", "format": "currency"},
     ], "rows": [
        ["1.1", "Concrete C30 in slabs", "m3", 120, 95.5, {"formula": "=D2*E2"}],
        ["1.2", "Blockwork 200mm", "m2", 480, 38.0, {"formula": "=D3*E3"}],
        ["1.3", "Plaster", "m2", 960, 12.5, {"formula": "=ROUND(D4*E4,2)"}],
     ], "totals": {"Amount": "sum", "Quantity": "count"}},
    {"name": "Summary", "columns": [{"header": "Metric", "format": "text"}, {"header": "Value", "format": "percent"}],
     "rows": [["Contingency", 0.07], ["Overhead", 0.12]], "as_table": False, "freeze_header": False},
]}}

PPTX = {"spec": {"artifact_type": "pptx", "title": "CTC ARCH AI Platform", "slides": [
    {"type": "title", "title": "CTC ARCH AI Platform", "subtitle": "Internal multi-model assistant"},
    {"type": "section", "title": "Overview"},
    {"type": "bullets", "title": "What it does", "bullets": ["Routes requests to the best model", "Generates documents", "Tracks cost"], "notes": "Speaker notes here."},
    {"type": "table", "title": "Benchmark", "table": {"headers": ["Model", "Quality", "Latency s"], "rows": [["Luna", 9.36, 2.08], ["Qwen Balanced", 8.91, 11.94]], "caption": "Averages"}},
    {"type": "bullets", "title": "Next steps", "bullets": ["Pilot", "Feedback", "Scale"]},
]}}


def _is_ooxml(content: bytes, expected_part: str) -> bool:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
    return "[Content_Types].xml" in names and any(name.startswith(expected_part) for name in names)


def test_docx_is_a_real_word_document():
    content = build(SpecEnvelope.model_validate(DOCX).spec)
    assert content[:2] == b"PK" and _is_ooxml(content, "word/")
    document = Document(io.BytesIO(content))
    texts = [paragraph.text for paragraph in document.paragraphs]
    assert "Weekly Progress Report" in texts[0]
    assert any("Status" == text for text in texts)
    assert any(paragraph.style.name == "List Bullet" for paragraph in document.paragraphs)
    assert any(paragraph.style.name == "List Number" for paragraph in document.paragraphs)
    assert len(document.tables) == 1 and document.tables[0].cell(0, 0).text == "Package"
    assert document.core_properties.title == "Weekly Progress Report"


def test_xlsx_is_a_real_workbook_with_formulas_and_formats():
    content = build(SpecEnvelope.model_validate(XLSX).spec)
    assert content[:2] == b"PK" and _is_ooxml(content, "xl/")
    workbook = load_workbook(io.BytesIO(content))
    assert workbook.sheetnames == ["BOQ", "Summary"]
    boq = workbook["BOQ"]
    assert boq["A1"].value == "Item" and boq["F1"].value == "Amount"
    assert boq["F2"].value == "=D2*E2" and boq["F4"].value == "=ROUND(D4*E4,2)"
    assert boq["F5"].value == "=SUM(F2:F4)" and boq["D5"].value == "=COUNT(D2:D4)"
    assert boq["E2"].number_format == "#,##0.00"
    assert boq.freeze_panes == "A2"
    assert boq.column_dimensions["B"].width == 40
    assert "T_BOQ" in boq.tables
    summary = workbook["Summary"]
    assert summary["B2"].number_format == "0.0%" and summary["B2"].value == 0.07
    assert summary.freeze_panes is None


def test_pptx_is_a_real_presentation():
    content = build(SpecEnvelope.model_validate(PPTX).spec)
    assert content[:2] == b"PK" and _is_ooxml(content, "ppt/")
    presentation = Presentation(io.BytesIO(content))
    assert len(presentation.slides) == 5
    first = presentation.slides[0]
    assert first.shapes.title.text == "CTC ARCH AI Platform"
    bullets = presentation.slides[2]
    assert bullets.placeholders[1].text_frame.text.startswith("Routes requests")
    assert bullets.notes_slide.notes_text_frame.text == "Speaker notes here."
    table_slide = presentation.slides[3]
    tables = [shape for shape in table_slide.shapes if shape.has_table]
    assert len(tables) == 1 and tables[0].table.cell(0, 0).text == "Model"
    assert tables[0].table.cell(1, 2).text == "2.08"


def test_builders_are_deterministic_in_structure():
    spec = SpecEnvelope.model_validate(PPTX).spec
    first, second = build(spec), build(spec)
    assert len(Presentation(io.BytesIO(first)).slides) == len(Presentation(io.BytesIO(second)).slides)
