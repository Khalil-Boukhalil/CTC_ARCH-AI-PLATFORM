from io import BytesIO

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook
from pptx import Presentation

from app.editing import EditPlan, apply_edit, inspect_artifact
from app.filenames import build_versioned_filename


def docx_bytes():
    document = Document()
    document.add_heading("Overview", level=1)
    document.add_paragraph("Keep this text.")
    document.add_heading("Conclusion", level=1)
    document.add_paragraph("Remove this text.")
    output = BytesIO(); document.save(output); return output.getvalue()


def xlsx_bytes():
    workbook = Workbook(); sheet = workbook.active; sheet.title = "BOQ"
    sheet.append(["Item", "Rate", "Amount"]); sheet.append(["Labour", 100, "=B2*2"])
    output = BytesIO(); workbook.save(output); return output.getvalue()


def pptx_bytes():
    presentation = Presentation()
    for title in ("First", "Last"):
        slide = presentation.slides.add_slide(presentation.slide_layouts[1]); slide.shapes.title.text = title
    output = BytesIO(); presentation.save(output); return output.getvalue()


def test_docx_remove_section_creates_valid_new_document_and_keeps_original():
    source = docx_bytes()
    plan = EditPlan(artifact_type="docx", operations=[{"op": "remove_section", "heading": "Conclusion"}])
    edited = apply_edit(source, plan)
    assert source == docx_bytes()
    assert "Conclusion" not in " ".join(p.text for p in Document(BytesIO(edited)).paragraphs)
    assert "Keep this text." in " ".join(p.text for p in Document(BytesIO(edited)).paragraphs)


def test_xlsx_modifies_values_preserves_formula_and_original():
    source = xlsx_bytes()
    plan = EditPlan(artifact_type="xlsx", operations=[{"op": "multiply_range", "sheet": "BOQ", "range": "B2:B2", "factor": 1.05}])
    edited = load_workbook(BytesIO(apply_edit(source, plan)), data_only=False)
    original = load_workbook(BytesIO(source), data_only=False)
    assert edited["BOQ"]["B2"].value == 105
    assert edited["BOQ"]["C2"].value == "=B2*2"
    assert original["BOQ"]["B2"].value == 100


def test_pptx_removes_only_requested_slide_and_preserves_original():
    source = pptx_bytes()
    plan = EditPlan(artifact_type="pptx", operations=[{"op": "remove_slide", "slide": 2}])
    edited = Presentation(BytesIO(apply_edit(source, plan)))
    assert len(edited.slides) == 1 and edited.slides[0].shapes.title.text == "First"
    assert len(Presentation(BytesIO(source)).slides) == 2


def test_edit_plan_rejects_arbitrary_or_unsafe_operations():
    with pytest.raises(Exception):
        EditPlan(artifact_type="xlsx", operations=[{"op": "run_python", "code": "evil()"}]).typed_operations()
    with pytest.raises(Exception):
        EditPlan(artifact_type="xlsx", operations=[{"op": "set_cell", "sheet": "BOQ", "cell": "A1", "formula": "=WEBSERVICE(\"x\")"}]).typed_operations()


def test_inventory_and_versioned_filename():
    assert inspect_artifact(docx_bytes(), "docx")["paragraphs"][0]["text"] == "Overview"
    # python-pptx Slides does not support slicing; every real PPTX edit request
    # failed with HTTP 400 before this was covered.
    slides = inspect_artifact(pptx_bytes(), "pptx")["slides"]
    assert [slide["number"] for slide in slides] == [1, 2] and "First" in slides[0]["texts"]
    assert build_versioned_filename("Progress_Report_v2.docx", "docx", 3) == "Progress_Report_v3.docx"
