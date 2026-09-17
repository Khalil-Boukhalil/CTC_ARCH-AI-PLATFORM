import pytest
from pydantic import ValidationError

from app.filenames import build_filename, is_safe_filename, slugify
from app.schema import LIMITS, Cell, SpecEnvelope


def xlsx_spec(**overrides):
    sheet = {
        "name": "BOQ",
        "columns": [
            {"header": "Item", "format": "text"},
            {"header": "Quantity", "format": "decimal"},
            {"header": "Rate", "format": "currency"},
            {"header": "Amount", "format": "currency"},
        ],
        "rows": [["Concrete", 120, 95.5, {"formula": "=B2*C2"}], ["Masonry", 80, 40, {"formula": "=B3*C3"}]],
        "totals": {"Amount": "sum"},
    }
    sheet.update(overrides)
    return {"spec": {"artifact_type": "xlsx", "title": "Estimate", "sheets": [sheet]}}


# ------------------------------------------------------------- schema
def test_valid_specs_for_all_types_validate():
    SpecEnvelope.model_validate(xlsx_spec())
    SpecEnvelope.model_validate({"spec": {"artifact_type": "docx", "title": "Report", "blocks": [
        {"type": "heading", "text": "Status", "level": 1}, {"type": "paragraph", "text": "On track."},
        {"type": "bullets", "items": ["a", "b"]}, {"type": "table", "table": {"headers": ["k", "v"], "rows": [["x", 1]]}},
    ]}})
    SpecEnvelope.model_validate({"spec": {"artifact_type": "pptx", "title": "Deck", "slides": [
        {"type": "title", "title": "Deck"}, {"type": "bullets", "title": "Points", "bullets": ["one", "two"]},
    ]}})


def test_unknown_fields_are_rejected():
    bad = xlsx_spec()
    bad["spec"]["macro"] = "Sub Auto_Open()"
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(bad)


def test_ragged_rows_are_rejected():
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(xlsx_spec(rows=[["Concrete", 1, 2]]))


def test_totals_must_reference_known_columns():
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(xlsx_spec(totals={"Nope": "sum"}))


def test_currency_codes_are_bounded_to_supported_excel_formats():
    valid = xlsx_spec()
    valid["spec"]["sheets"][0]["columns"][2]["currency_code"] = "AED"
    SpecEnvelope.model_validate(valid)
    invalid = xlsx_spec()
    invalid["spec"]["sheets"][0]["columns"][2]["currency_code"] = "=CMD()"
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(invalid)


@pytest.mark.parametrize("formula", [
    "=HYPERLINK(\"http://evil\",\"x\")", "=WEBSERVICE(\"http://x\")", "=[Book2]Sheet1!A1", "=INDIRECT(\"A1\")",
    "=cmd|' /C calc'!A0", "=B2*C2;DROP TABLE", "='C:\\path\\[x.xlsx]Sheet'!A1",
])
def test_dangerous_formulas_are_rejected(formula):
    with pytest.raises(ValidationError):
        Cell(formula=formula)


@pytest.mark.parametrize("formula", ["=B2*C2", "SUM(D2:D40)", "=ROUND(B2*C2*(1+0.07),2)", "=IF(B2>0,B2*C2,0)"])
def test_whitelisted_formulas_are_accepted(formula):
    assert Cell(formula=formula).formula.startswith("=")


def test_sheet_name_characters_are_validated():
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(xlsx_spec(name="Bad/Name"))
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(xlsx_spec(name="x" * 32))


def test_oversized_specs_are_rejected():
    too_many_rows = xlsx_spec(rows=[["a", 1, 1, 1]] * (LIMITS["xlsx_rows"] + 1))
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(too_many_rows)
    too_many_slides = {"spec": {"artifact_type": "pptx", "title": "Deck",
                                "slides": [{"type": "title", "title": "t"}] * (LIMITS["pptx_slides"] + 1)}}
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(too_many_slides)
    wall_of_text = {"spec": {"artifact_type": "pptx", "title": "Deck",
                             "slides": [{"type": "bullets", "title": "t", "bullets": ["x" * 400]}]}}
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate(wall_of_text)


def test_wrong_or_missing_type_is_rejected():
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate({"spec": {"artifact_type": "exe", "title": "x"}})
    with pytest.raises(ValidationError):
        SpecEnvelope.model_validate({"spec": {"title": "x"}})


# ------------------------------------------------------------- filenames
@pytest.mark.parametrize("title,expected_stem", [
    ("Estimate Project", "Estimate_Project"),
    ("../../etc/passwd", "etc_passwd"),
    ("..\\..\\windows\\system32", "windows_system32"),
    ("C:\\Users\\x\\report", "C_Users_x_report"),
    ("report.docx.exe", "report.docx.exe"),
    ("   ", "artifact"),
    ("con", "artifact"),
    ("Résumé du projet: phase 2", "Resume_du_projet_phase_2"),
    ("....", "artifact"),
    ("x" * 300, "x" * 60),
])
def test_slugify_neutralises_paths_and_reserved_names(title, expected_stem):
    assert slugify(title) == expected_stem


def test_build_filename_and_safety_check():
    name = build_filename("../secret/../BOQ 2026", "xlsx")
    assert name == "secret_BOQ_2026.xlsx"
    assert is_safe_filename(name)
    for bad in ("../x.docx", "a/b.docx", "a\\b.docx", ".hidden.docx", "x y.docx", ""):
        assert not is_safe_filename(bad)
    with pytest.raises(ValueError):
        build_filename("x", "exe")
