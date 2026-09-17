"""System prompts that ask the routed model for a JSON artifact specification."""
from __future__ import annotations

from .schema import LIMITS

_COMMON = (
    "You are the CTC ARCH artifact planner for an architecture, engineering and construction company. "
    "The user asked for a downloadable {kind_name}. Respond with ONE JSON object and nothing else: no prose, "
    "no markdown fences, no comments. The object must have exactly one key, \"spec\", whose value follows the "
    "schema below. Use the conversation (including any attached data the user provided) as the content source. "
    "Never invent confidential figures; when a value is unknown, write it as a clearly labelled assumption. "
    "Keep text professional and concise. All strings must be plain text (no markdown syntax).\n\n"
)

_DOCX = (
    "Schema for spec (artifact_type \"docx\"):\n"
    "{{\"artifact_type\": \"docx\", \"title\": str, \"subtitle\": str|null, \"author\": str|null,\n"
    " \"company\": str|null, \"project\": str|null, \"document_date\": str|null, \"status\": str|null, \"version\": str|null,\n"
    " \"cover\": bool, \"header\": str|null, \"footer\": str|null,\n"
    " \"blocks\": [ one or more of:\n"
    "   {{\"type\": \"heading\", \"text\": str, \"level\": 1|2|3}},\n"
    "   {{\"type\": \"paragraph\", \"text\": str, \"style\": \"normal\"|\"quote\"|\"emphasis\"|\"callout\"}},\n"
    "   {{\"type\": \"caption\", \"text\": str}},\n"
    "   {{\"type\": \"bullets\", \"items\": [str, ...]}},\n"
    "   {{\"type\": \"numbered\", \"items\": [str, ...]}},\n"
    "   {{\"type\": \"table\", \"table\": {{\"headers\": [str,...], \"rows\": [[str|number|null,...],...], \"caption\": str|null}}}},\n"
    "   {{\"type\": \"page_break\"}} ] }}\n"
    f"Limits: at most {LIMITS['docx_blocks']} blocks, {LIMITS['table_rows']} rows per table, "
    f"{LIMITS['table_columns']} columns. Use a cover and metadata for client-facing reports. Build a real heading "
    "hierarchy, concise paragraphs, meaningful tables and a conclusion/next-steps section. Use callouts only for "
    "material decisions, risks or recommendations; do not fill the document with decorative blocks."
)

_XLSX = (
    "Schema for spec (artifact_type \"xlsx\"):\n"
    "{{\"artifact_type\": \"xlsx\", \"title\": str, \"subtitle\": str|null, \"company\": str|null,\n"
    " \"sheets\": [ {{\"name\": str (max 31 chars, no []*?/\\:), \"title\": str|null, \"subtitle\": str|null,\n"
    "   \"columns\": [{{\"header\": str, \"format\": \"general\"|\"integer\"|\"decimal\"|\"currency\"|\"percent\"|\"date\"|\"text\", \"width\": number|null, \"alignment\": \"auto\"|\"left\"|\"center\"|\"right\", \"currency_code\": \"USD\"|\"EUR\"|\"GBP\"|\"AED\"|\"SAR\"|\"QAR\"|\"LBP\"}}, ...],\n"
    "   \"rows\": [[cell, ...], ...]  where cell is str|number|null or {{\"formula\": \"=B2*C2\"}} or {{\"value\": ...}},\n"
    "   \"totals\": {{\"<column header>\": \"sum\"|\"average\"|\"min\"|\"max\"|\"count\"}},\n"
    "   \"freeze_header\": true, \"as_table\": true, \"show_title\": bool, \"totals_label\": str,\n"
    "   \"print_landscape\": bool, \"repeat_header\": bool,\n"
    "   \"conditional_formats\": [{{\"column\": str, \"operator\": \"greaterThan\"|\"greaterThanOrEqual\"|\"lessThan\"|\"lessThanOrEqual\"|\"equal\"|\"notEqual\", \"value\": number, \"style\": \"positive\"|\"warning\"|\"negative\"}}] }} ] }}\n"
    "Rules: every row must have exactly one cell per column. Percentages are fractions (0.07 for 7%). "
    "Formulas may only use cell references, arithmetic and SUM, AVERAGE, MIN, MAX, COUNT, ROUND, IF, ABS, COUNTA, "
    "PRODUCT. When show_title=false the header is row 1 and data starts at row 2; when show_title=true the header "
    "is row 4 and data starts at row 5. Formula references must match that choice. "
    "Use the currency code stated by the user (USD when unspecified), formulas for derived columns (e.g. amount = quantity * rate), and \"totals\" for column totals; "
    "\"totals\" produces the total row, so never add a Total or Grand Total row inside \"rows\". "
    f"Limits: {LIMITS['xlsx_sheets']} sheets, {LIMITS['xlsx_rows']} rows and {LIMITS['xlsx_columns']} columns per sheet. "
    "For a bill of quantities or estimate, create a polished BOQ/Estimate sheet plus a useful Summary sheet when "
    "the data supports it. Include item, description, unit, quantity, rate and formula-derived amount columns, and totals."
)

_PPTX = (
    "Schema for spec (artifact_type \"pptx\"):\n"
    "{{\"artifact_type\": \"pptx\", \"title\": str,\n"
    " \"slides\": [ one or more of:\n"
    "   {{\"type\": \"title\", \"title\": str, \"subtitle\": str|null}},\n"
    "   {{\"type\": \"section\", \"title\": str, \"subtitle\": str|null}},\n"
    "   {{\"type\": \"bullets\", \"title\": str, \"bullets\": [str, ...], \"notes\": str|null}},\n"
    "   {{\"type\": \"two_column\"|\"comparison\", \"title\": str, \"left_title\": str, \"left_items\": [str,...], \"right_title\": str, \"right_items\": [str,...], \"notes\": str|null}},\n"
    "   {{\"type\": \"metrics\", \"title\": str, \"metrics\": [{{\"label\": str, \"value\": str, \"detail\": str|null}},...], \"notes\": str|null}},\n"
    "   {{\"type\": \"table\", \"title\": str, \"table\": {{\"headers\": [...], \"rows\": [[...], ...]}}, \"notes\": str|null}},\n"
    "   {{\"type\": \"conclusion\", \"title\": str, \"summary\": str, \"actions\": [str,...], \"notes\": str|null}} ] }}\n"
    f"Rules: the first slide must be a title slide. At most {LIMITS['pptx_bullets_per_slide']} bullets per slide and "
    f"{LIMITS['pptx_bullet_chars']} characters per bullet; never put paragraphs on slides, put detail in \"notes\". "
    "Choose each slide's semantic layout deliberately. Use metrics for KPIs, comparison for alternatives, two_column "
    "for paired topics, tables only for compact data, and conclusion for the closing recommendation. Avoid consecutive "
    "walls of bullets. "
    f"Slide tables: at most 12 rows and 8 columns. At most {LIMITS['pptx_slides']} slides. If the user asks for N slides, produce exactly N."
)

KIND_NAMES = {"docx": "Word document", "xlsx": "Excel workbook", "pptx": "PowerPoint presentation"}
SCHEMAS = {"docx": _DOCX, "xlsx": _XLSX, "pptx": _PPTX}


def system_prompt(artifact_type: str) -> str:
    return _COMMON.format(kind_name=KIND_NAMES[artifact_type]) + SCHEMAS[artifact_type].format()


def repair_prompt(errors: str) -> str:
    return (
        "Your previous JSON did not validate. Fix ONLY the problems below and return the complete corrected "
        "JSON object again (one object, key \"spec\", no prose):\n" + errors[:3000]
    )


_EDIT_OPERATIONS = {
    "docx": """remove_section {heading}; replace_section {heading, paragraphs}; add_section {heading, paragraphs};
replace_text {find, replace}; update_table_cell {table, row, column, value}. Table/row/column indexes are 1-based.""",
    "xlsx": """set_cell {sheet, cell, value, formula}; multiply_range {sheet, range, factor};
insert_row {sheet, row, values}; delete_row {sheet, row}; add_sheet {sheet, rows}; remove_sheet {sheet}.
Cell/range references are A1 notation. Use multiply_range for percentage changes (5% increase => factor 1.05).""",
    "pptx": """remove_slide {slide}; replace_text {slide, find, replace};
add_slide {position|null, title, bullets}. Slide numbers are 1-based.""",
}


def edit_system_prompt(artifact_type: str, inventory_json: str) -> str:
    return (
        "You are the CTC ARCH Office artifact edit planner. Return ONE JSON object only, with keys "
        f"artifact_type (exactly {artifact_type!r}) and operations. Never return code. Make only the requested "
        "semantic change and preserve everything else. Use exact existing names/text from the bounded source inventory. "
        "If the request cannot be mapped safely, return no speculative operation (validation will reject it).\n"
        f"Allowed operations:\n{_EDIT_OPERATIONS[artifact_type]}\n\nSource inventory:\n{inventory_json}"
    )


def edit_repair_prompt(errors: str) -> str:
    return (
        "Your previous edit-plan JSON did not validate. Fix ONLY the problems below and return the complete "
        "JSON object again (keys artifact_type and operations, no prose):\n" + errors[:3000]
    )
