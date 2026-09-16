"""Render a validated XlsxSpec to a real .xlsx with openpyxl.

Formulas reach this module only after the schema whitelist; openpyxl writes
them as cell formulas (no evaluation, no macros, no external links).
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table as XlTable, TableStyleInfo

from ..schema import NUMBER_FORMATS, Cell, Sheet, XlsxSpec

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TOTAL_FONT = Font(bold=True)
TOTAL_FILL = PatternFill("solid", fgColor="E8EEF5")
THIN = Side(style="thin", color="C9D3DF")
BORDER = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
TOTAL_FUNCTIONS = {"sum": "SUM", "average": "AVERAGE", "min": "MIN", "max": "MAX", "count": "COUNT"}


def _cell_content(value):
    if isinstance(value, Cell):
        return value.formula if value.formula else value.value
    return value


def _auto_width(sheet: Sheet, column_index: int) -> float:
    header = sheet.columns[column_index].header
    longest = len(str(header))
    for row in sheet.rows[:200]:
        content = _cell_content(row[column_index])
        if content is not None:
            longest = max(longest, len(str(content)))
    return min(60.0, max(10.0, longest * 1.1 + 2))


def _write_sheet(workbook: Workbook, sheet: Sheet, first: bool) -> None:
    worksheet = workbook.active if first else workbook.create_sheet()
    worksheet.title = sheet.name
    width = len(sheet.columns)

    for index, column in enumerate(sheet.columns, start=1):
        cell = worksheet.cell(row=1, column=index, value=column.header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        worksheet.column_dimensions[get_column_letter(index)].width = column.width or _auto_width(sheet, index - 1)

    for row_offset, row in enumerate(sheet.rows, start=2):
        for column_index, value in enumerate(row, start=1):
            content = _cell_content(value)
            cell = worksheet.cell(row=row_offset, column=column_index, value=content)
            number_format = NUMBER_FORMATS[sheet.columns[column_index - 1].format]
            if number_format != "General":
                cell.number_format = number_format
            cell.border = BORDER
            if isinstance(content, (int, float)) or (isinstance(content, str) and content.startswith("=")):
                cell.alignment = Alignment(horizontal="right")

    last_data_row = len(sheet.rows) + 1
    if sheet.totals and sheet.rows:
        total_row = last_data_row + 1
        label_cell = worksheet.cell(row=total_row, column=1, value="Total")
        label_cell.font = TOTAL_FONT
        label_cell.fill = TOTAL_FILL
        label_cell.border = BORDER
        header_to_index = {column.header: index for index, column in enumerate(sheet.columns, start=1)}
        for header, function in sheet.totals.items():
            column_index = header_to_index[header]
            letter = get_column_letter(column_index)
            cell = worksheet.cell(
                row=total_row, column=column_index,
                value=f"={TOTAL_FUNCTIONS[function]}({letter}2:{letter}{last_data_row})",
            )
            cell.font = TOTAL_FONT
            cell.fill = TOTAL_FILL
            cell.border = BORDER
            cell.number_format = NUMBER_FORMATS[sheet.columns[column_index - 1].format]
            cell.alignment = Alignment(horizontal="right")
        for column_index in range(2, width + 1):
            cell = worksheet.cell(row=total_row, column=column_index)
            cell.fill = TOTAL_FILL
            cell.border = BORDER

    if sheet.freeze_header:
        worksheet.freeze_panes = "A2"
    if sheet.as_table and sheet.rows:
        reference = f"A1:{get_column_letter(width)}{last_data_row}"
        table_name = "T_" + "".join(ch if ch.isalnum() else "_" for ch in sheet.name)[:40]
        table = XlTable(displayName=table_name, ref=reference)
        table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        worksheet.add_table(table)
    worksheet.sheet_view.showGridLines = True


def build_xlsx(spec: XlsxSpec) -> bytes:
    workbook = Workbook()
    workbook.properties.title = spec.title[:255]
    workbook.properties.creator = "CTC ARCH AI"
    for index, sheet in enumerate(spec.sheets):
        _write_sheet(workbook, sheet, first=index == 0)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
