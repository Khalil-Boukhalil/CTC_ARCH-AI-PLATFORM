"""Professional estimation/business XLSX renderer for validated specs."""
from __future__ import annotations

import io
import re

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table as XlTable, TableStyleInfo

from ..schema import NUMBER_FORMATS, Cell, Sheet, XlsxSpec

NAVY = "1F3A5F"
BLUE = "2F75B5"
PALE_BLUE = "DCE6F1"
PALE_GREY = "F4F7FA"
WHITE = "FFFFFF"
HEADER_FILL = PatternFill("solid", fgColor=NAVY)
HEADER_FONT = Font(name="Aptos", bold=True, color=WHITE, size=10)
TOTAL_FONT = Font(name="Aptos", bold=True, color=NAVY)
TOTAL_FILL = PatternFill("solid", fgColor=PALE_BLUE)
THIN = Side(style="thin", color="CBD5E1")
BORDER = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
TOTAL_FUNCTIONS = {"sum": "SUM", "average": "AVERAGE", "min": "MIN", "max": "MAX", "count": "COUNT"}
CF_FILLS = {
    "positive": PatternFill("solid", fgColor="E2F0D9"),
    "warning": PatternFill("solid", fgColor="FFF2CC"),
    "negative": PatternFill("solid", fgColor="FCE4D6"),
}
CURRENCY_FORMATS = {
    "USD": '"$"#,##0.00;[Red]-"$"#,##0.00',
    "EUR": '"€"#,##0.00;[Red]-"€"#,##0.00',
    "GBP": '"£"#,##0.00;[Red]-"£"#,##0.00',
    "AED": '"AED "#,##0.00;[Red]-"AED "#,##0.00',
    "SAR": '"SAR "#,##0.00;[Red]-"SAR "#,##0.00',
    "QAR": '"QAR "#,##0.00;[Red]-"QAR "#,##0.00',
    "LBP": '"LBP "#,##0;[Red]-"LBP "#,##0',
}


def _number_format(column) -> str:
    return CURRENCY_FORMATS[column.currency_code] if column.format == "currency" else NUMBER_FORMATS[column.format]


def _cell_content(value):
    return value.formula if isinstance(value, Cell) and value.formula else value.value if isinstance(value, Cell) else value


def _auto_width(sheet: Sheet, column_index: int) -> float:
    longest = len(str(sheet.columns[column_index].header))
    for row in sheet.rows[:250]:
        content = _cell_content(row[column_index])
        if content is not None:
            longest = max(longest, min(70, len(str(content))))
    return min(55.0, max(10.0, longest * 1.05 + 2))


def _safe_table_name(sheet_name: str, index: int) -> str:
    stem = re.sub(r"[^A-Za-z0-9_]", "_", sheet_name)[:35] or "Sheet"
    if stem[0].isdigit():
        stem = "S_" + stem
    return f"T_{index}_{stem}"


def _write_sheet(workbook: Workbook, sheet: Sheet, first: bool, table_index: int, workbook_title: str) -> None:
    worksheet = workbook.active if first else workbook.create_sheet()
    worksheet.title = sheet.name
    width = len(sheet.columns)
    title_rows = 3 if sheet.show_title else 0
    header_row = title_rows + 1
    first_data_row = header_row + 1

    if sheet.show_title:
        worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=width)
        title = worksheet.cell(1, 1, sheet.title or workbook_title)
        title.font = Font(name="Aptos Display", bold=True, color=NAVY, size=18)
        title.alignment = Alignment(vertical="center")
        worksheet.row_dimensions[1].height = 30
        worksheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=width)
        subtitle = worksheet.cell(2, 1, sheet.subtitle or "Prepared by CTC ARCH AI")
        subtitle.font = Font(name="Aptos", italic=True, color="64748B", size=10)
        worksheet.row_dimensions[2].height = 20

    for index, column in enumerate(sheet.columns, start=1):
        cell = worksheet.cell(row=header_row, column=index, value=column.header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        worksheet.column_dimensions[get_column_letter(index)].width = column.width or _auto_width(sheet, index - 1)
    worksheet.row_dimensions[header_row].height = 26

    for row_offset, row in enumerate(sheet.rows, start=first_data_row):
        worksheet.row_dimensions[row_offset].height = 21
        for column_index, value in enumerate(row, start=1):
            content = _cell_content(value)
            cell = worksheet.cell(row=row_offset, column=column_index, value=content)
            cell.font = Font(name="Aptos", size=10)
            cell.border = BORDER
            if (row_offset - first_data_row) % 2:
                cell.fill = PatternFill("solid", fgColor=PALE_GREY)
            number_format = _number_format(sheet.columns[column_index - 1])
            if number_format != "General":
                cell.number_format = number_format
            alignment = sheet.columns[column_index - 1].alignment
            if alignment == "auto":
                alignment = "right" if isinstance(content, (int, float)) or (isinstance(content, str) and content.startswith("=")) else "left"
            cell.alignment = Alignment(horizontal=alignment, vertical="top", wrap_text=True)

    last_data_row = first_data_row + len(sheet.rows) - 1
    total_row = None
    if sheet.totals and sheet.rows:
        total_row = last_data_row + 1
        label_cell = worksheet.cell(row=total_row, column=1, value=sheet.totals_label)
        label_cell.alignment = Alignment(horizontal="right")
        header_to_index = {column.header: index for index, column in enumerate(sheet.columns, start=1)}
        for header, function in sheet.totals.items():
            column_index = header_to_index[header]
            letter = get_column_letter(column_index)
            worksheet.cell(row=total_row, column=column_index, value=f"={TOTAL_FUNCTIONS[function]}({letter}{first_data_row}:{letter}{last_data_row})")
        for column_index in range(1, width + 1):
            cell = worksheet.cell(row=total_row, column=column_index)
            cell.font = TOTAL_FONT
            cell.fill = TOTAL_FILL
            cell.border = Border(top=Side(style="medium", color=BLUE), bottom=THIN)
            cell.number_format = _number_format(sheet.columns[column_index - 1])
            if column_index > 1:
                cell.alignment = Alignment(horizontal="right")
        worksheet.row_dimensions[total_row].height = 23

    if sheet.freeze_header:
        worksheet.freeze_panes = f"A{first_data_row}"
    if sheet.as_table and sheet.rows:
        reference = f"A{header_row}:{get_column_letter(width)}{last_data_row}"
        table = XlTable(displayName=_safe_table_name(sheet.name, table_index), ref=reference)
        table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showFirstColumn=False, showLastColumn=False)
        worksheet.add_table(table)
    for rule in sheet.conditional_formats:
        if not sheet.rows:
            break
        column_index = next(i for i, column in enumerate(sheet.columns, 1) if column.header == rule.column)
        letter = get_column_letter(column_index)
        worksheet.conditional_formatting.add(
            f"{letter}{first_data_row}:{letter}{last_data_row}",
            CellIsRule(operator=rule.operator, formula=[str(rule.value)], fill=CF_FILLS[rule.style]),
        )

    worksheet.auto_filter.ref = f"A{header_row}:{get_column_letter(width)}{last_data_row}" if sheet.rows else None
    worksheet.sheet_view.showGridLines = False
    worksheet.print_title_rows = f"{header_row}:{header_row}" if sheet.repeat_header else None
    worksheet.page_setup.orientation = "landscape" if sheet.print_landscape else "portrait"
    worksheet.page_setup.fitToWidth = 1
    worksheet.page_setup.fitToHeight = 0
    worksheet.sheet_properties.pageSetUpPr.fitToPage = True
    worksheet.oddHeader.center.text = sheet.title or workbook_title
    worksheet.oddFooter.left.text = "CTC ARCH"
    worksheet.oddFooter.right.text = "Page &P of &N"
    worksheet.print_area = f"A1:{get_column_letter(width)}{total_row or max(header_row, last_data_row)}"


def build_xlsx(spec: XlsxSpec) -> bytes:
    workbook = Workbook()
    workbook.properties.title = spec.title[:255]
    workbook.properties.subject = (spec.subtitle or "")[:255]
    workbook.properties.creator = spec.company or "CTC ARCH AI"
    for index, sheet in enumerate(spec.sheets, start=1):
        _write_sheet(workbook, sheet, first=index == 1, table_index=index, workbook_title=spec.title)
    workbook.active = 0
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
