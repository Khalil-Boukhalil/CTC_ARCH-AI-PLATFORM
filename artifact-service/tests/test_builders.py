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
    assert "Weekly Progress Report" in texts
    assert any("Status" == text for text in texts)
    assert any(paragraph.style.name == "List Bullet" for paragraph in document.paragraphs)
    assert any(paragraph.style.name == "List Number" for paragraph in document.paragraphs)
    assert len(document.tables) >= 2 and document.tables[-1].cell(0, 0).text == "Package"
    assert document.core_properties.title == "Weekly Progress Report"
    title_paragraph = next(paragraph for paragraph in document.paragraphs if paragraph.text == "Weekly Progress Report")
    assert "pBdr" not in title_paragraph._p.xml and "pBdr" not in document.styles["Title"].element.xml
    assert document.sections[0].header.paragraphs[0].text == "CTC ARCH"
    assert "Page" in document.sections[0].footer.paragraphs[0].text


def test_xlsx_is_a_real_workbook_with_formulas_and_formats():
    content = build(SpecEnvelope.model_validate(XLSX).spec)
    assert content[:2] == b"PK" and _is_ooxml(content, "xl/")
    workbook = load_workbook(io.BytesIO(content))
    assert workbook.sheetnames == ["BOQ", "Summary"]
    boq = workbook["BOQ"]
    assert boq["A1"].value == "Item" and boq["F1"].value == "Amount"
    assert boq["F2"].value == "=D2*E2" and boq["F4"].value == "=ROUND(D4*E4,2)"
    assert boq["F5"].value == "=SUM(F2:F4)" and boq["D5"].value == "=COUNT(D2:D4)"
    assert boq["E2"].number_format == '"$"#,##0.00;[Red]-"$"#,##0.00'
    assert boq.freeze_panes == "A2"
    assert boq.column_dimensions["B"].width == 40
    assert "T_1_BOQ" in boq.tables
    summary = workbook["Summary"]
    assert summary["B2"].number_format == "0.0%" and summary["B2"].value == 0.07
    assert summary.freeze_panes is None


def test_pptx_is_a_real_presentation():
    content = build(SpecEnvelope.model_validate(PPTX).spec)
    assert content[:2] == b"PK" and _is_ooxml(content, "ppt/")
    presentation = Presentation(io.BytesIO(content))
    assert len(presentation.slides) == 5
    first = presentation.slides[0]
    assert any(shape.text == "CTC ARCH AI Platform" for shape in first.shapes if hasattr(shape, "text"))
    bullets = presentation.slides[2]
    assert any("Routes requests" in shape.text for shape in bullets.shapes if hasattr(shape, "text"))
    assert bullets.notes_slide.notes_text_frame.text == "Speaker notes here."
    table_slide = presentation.slides[3]
    tables = [shape for shape in table_slide.shapes if shape.has_table]
    assert len(tables) == 1 and tables[0].table.cell(0, 0).text == "Model"
    assert tables[0].table.cell(1, 2).text == "2.08"
    assert presentation.slide_width / presentation.slide_height > 1.7


def test_builders_are_deterministic_in_structure():
    spec = SpecEnvelope.model_validate(PPTX).spec
    first, second = build(spec), build(spec)
    assert len(Presentation(io.BytesIO(first)).slides) == len(Presentation(io.BytesIO(second)).slides)


def test_professional_semantic_features_render_safely():
    docx_spec = SpecEnvelope.model_validate({"spec": {
        "artifact_type": "docx", "title": "Client Report", "subtitle": "Executive issue review",
        "company": "CTC ARCH", "project": "Project North", "status": "For review", "version": "1.0",
        "header": "Project North | Client Report", "footer": "Confidential",
        "blocks": [{"type": "heading", "text": "Executive summary", "level": 1},
                   {"type": "paragraph", "text": "A material decision is required.", "style": "callout"},
                   {"type": "caption", "text": "Table 1 — Key controls"},
                   {"type": "table", "table": {"headers": ["Control", "Status"],
                    "rows": [["Programme", "At risk"], ["Commercial", "Controlled"]], "emphasize_last_row": True}}],
    }}).spec
    document = Document(io.BytesIO(build(docx_spec)))
    assert document.core_properties.subject == "Executive issue review"
    assert document.sections[0].header.paragraphs[0].text == "Project North | Client Report"
    assert len(document.tables) == 2  # cover metadata + content table

    xlsx_spec = SpecEnvelope.model_validate({"spec": {
        "artifact_type": "xlsx", "title": "Cost Plan", "subtitle": "Revision 2", "company": "CTC ARCH",
        "sheets": [{"name": "Estimate", "title": "Detailed Cost Estimate", "subtitle": "Amounts exclude VAT",
            "show_title": True, "columns": [
                {"header": "Item", "format": "text"}, {"header": "Quantity", "format": "decimal"},
                {"header": "Rate", "format": "currency"}, {"header": "Amount", "format": "currency"}],
            "rows": [["Concrete", 10, 95.5, {"formula": "=B5*C5"}], ["Masonry", 20, 30, {"formula": "=B6*C6"}]],
            "totals": {"Amount": "sum"}, "totals_label": "Grand Total",
            "conditional_formats": [{"column": "Amount", "operator": "greaterThan", "value": 500, "style": "warning"}]}],
    }}).spec
    workbook = load_workbook(io.BytesIO(build(xlsx_spec)))
    estimate = workbook["Estimate"]
    assert estimate.merged_cells.ranges and estimate["A1"].value == "Detailed Cost Estimate"
    assert estimate["A4"].value == "Item" and estimate["D5"].value == "=B5*C5"
    assert estimate["D7"].value == "=SUM(D5:D6)" and estimate["A7"].value == "Grand Total"
    assert estimate.freeze_panes == "A5" and estimate.sheet_view.showGridLines is False
    assert estimate.print_title_rows == "$4:$4" and len(estimate.conditional_formatting) == 1

    pptx_spec = SpecEnvelope.model_validate({"spec": {"artifact_type": "pptx", "title": "Recovery Plan", "slides": [
        {"type": "title", "title": "Recovery Plan", "subtitle": "Executive review"},
        {"type": "metrics", "title": "Current position", "metrics": [
            {"label": "Delay", "value": "18 days", "detail": "Against baseline"},
            {"label": "Cost variance", "value": "+12%", "detail": "Forecast"}]},
        {"type": "comparison", "title": "Options", "left_title": "Option A", "left_items": ["Targeted acceleration"],
         "right_title": "Option B", "right_items": ["Full resequencing"]},
        {"type": "conclusion", "title": "Recommendation", "summary": "Adopt targeted acceleration.",
         "actions": ["Approve labour cap", "Issue revised sequence"]}],
    }}).spec
    presentation = Presentation(io.BytesIO(build(pptx_spec)))
    assert len(presentation.slides) == 4
    all_text = "\n".join(shape.text for slide in presentation.slides for shape in slide.shapes if hasattr(shape, "text"))
    for expected in ("18 days", "Option A", "Recommendation", "Adopt targeted acceleration"):
        assert expected in all_text
