"""Regressions captured from the first live run (2026-09-16, GPT-5.6 Luna).

The model returned a valid spec that contained its own "Grand Total" row inside
`rows` *and* declared `totals`; the automatic totals row then summed the model's
total again (110,550 became 221,100). The server must produce exactly one total.
"""
import io

from openpyxl import load_workbook

from app.builders import build
from app.schema import SpecEnvelope

LIVE_SPEC = {"spec": {"artifact_type": "xlsx", "title": "Construction Cost Estimate", "sheets": [{
    "name": "Cost Estimate",
    "columns": [{"header": "Item", "format": "text"}, {"header": "Quantity", "format": "decimal"},
                {"header": "Unit Price", "format": "decimal"}, {"header": "Total", "format": "decimal"}],
    "rows": [
        ["Site preparation", 1, 5000, {"formula": "=B2*C2"}],
        ["Concrete foundation", 120, 185, {"formula": "=B3*C3"}],
        ["Structural steel framing", 8, 4200, {"formula": "=B4*C4"}],
        ["Roofing installation", 2500, 12.5, {"formula": "=B5*C5"}],
        ["Electrical installation", 1, 18500, {"formula": "=B6*C6"}],
        ["Grand Total", None, None, {"formula": "=SUM(D2:D6)"}],
    ],
    "totals": {"Total": "sum"},
}]}}


def _sheet(spec):
    return load_workbook(io.BytesIO(build(SpecEnvelope.model_validate(spec).spec))).active


def test_model_supplied_total_row_is_not_double_counted():
    sheet = _sheet(LIVE_SPEC)
    labels = [sheet.cell(row=r, column=1).value for r in range(1, sheet.max_row + 1)]
    assert labels.count("Total") == 1 and "Grand Total" not in labels
    assert sheet.max_row == 7  # header + 5 items + one totals row
    assert sheet["D7"].value == "=SUM(D2:D6)"
    products = [sheet.cell(row=r, column=2).value * sheet.cell(row=r, column=3).value for r in range(2, 7)]
    assert sum(products) == 110550.0


def test_literal_total_rows_and_variants_are_also_absorbed():
    spec = {"spec": {**LIVE_SPEC["spec"]}}
    spec["spec"]["sheets"] = [{**LIVE_SPEC["spec"]["sheets"][0], "rows": LIVE_SPEC["spec"]["sheets"][0]["rows"][:5]
                               + [["TOTAL:", None, None, 110550], ["Grand total", None, None, {"formula": "=SUM(D2:D6)"}]]}]
    sheet = _sheet(spec)
    assert sheet.max_row == 7 and sheet["D7"].value == "=SUM(D2:D6)"


def test_total_row_is_kept_when_no_totals_are_declared():
    spec = {"spec": {**LIVE_SPEC["spec"]}}
    spec["spec"]["sheets"] = [{**LIVE_SPEC["spec"]["sheets"][0], "totals": {}}]
    sheet = _sheet(spec)
    assert sheet.max_row == 7 and sheet["A7"].value == "Grand Total" and sheet["D7"].value == "=SUM(D2:D6)"


def test_items_that_merely_mention_total_are_not_dropped():
    spec = {"spec": {**LIVE_SPEC["spec"]}}
    spec["spec"]["sheets"] = [{**LIVE_SPEC["spec"]["sheets"][0],
                               "rows": LIVE_SPEC["spec"]["sheets"][0]["rows"][:5] + [["Total station survey", 2, 300, {"formula": "=B7*C7"}]]}]
    sheet = _sheet(spec)
    assert sheet["A7"].value == "Total station survey" and sheet["A8"].value == "Total"
