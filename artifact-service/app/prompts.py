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
    " \"blocks\": [ one or more of:\n"
    "   {{\"type\": \"heading\", \"text\": str, \"level\": 1|2|3}},\n"
    "   {{\"type\": \"paragraph\", \"text\": str, \"style\": \"normal\"|\"quote\"|\"emphasis\"}},\n"
    "   {{\"type\": \"bullets\", \"items\": [str, ...]}},\n"
    "   {{\"type\": \"numbered\", \"items\": [str, ...]}},\n"
    "   {{\"type\": \"table\", \"table\": {{\"headers\": [str,...], \"rows\": [[str|number|null,...],...], \"caption\": str|null}}}},\n"
    "   {{\"type\": \"page_break\"}} ] }}\n"
    f"Limits: at most {LIMITS['docx_blocks']} blocks, {LIMITS['table_rows']} rows per table, "
    f"{LIMITS['table_columns']} columns. Structure the document with headings; start with an introduction "
    "paragraph and end with a conclusion or next steps where appropriate."
)

_XLSX = (
    "Schema for spec (artifact_type \"xlsx\"):\n"
    "{{\"artifact_type\": \"xlsx\", \"title\": str,\n"
    " \"sheets\": [ {{\"name\": str (max 31 chars, no []*?/\\:),\n"
    "   \"columns\": [{{\"header\": str, \"format\": \"general\"|\"integer\"|\"decimal\"|\"currency\"|\"percent\"|\"date\"|\"text\", \"width\": number|null}}, ...],\n"
    "   \"rows\": [[cell, ...], ...]  where cell is str|number|null or {{\"formula\": \"=B2*C2\"}} or {{\"value\": ...}},\n"
    "   \"totals\": {{\"<column header>\": \"sum\"|\"average\"|\"min\"|\"max\"|\"count\"}},\n"
    "   \"freeze_header\": true, \"as_table\": true }} ] }}\n"
    "Rules: every row must have exactly one cell per column. Percentages are fractions (0.07 for 7%). "
    "Formulas may only use cell references, arithmetic and SUM, AVERAGE, MIN, MAX, COUNT, ROUND, IF, ABS, COUNTA, "
    "PRODUCT; the header is row 1 and data starts at row 2, so the first data row is row 2. "
    "Use formulas for derived columns (e.g. amount = quantity * rate) and \"totals\" for column totals; "
    "\"totals\" produces the total row, so never add a Total or Grand Total row inside \"rows\". "
    f"Limits: {LIMITS['xlsx_sheets']} sheets, {LIMITS['xlsx_rows']} rows and {LIMITS['xlsx_columns']} columns per sheet. "
    "For a bill of quantities or estimate, include item, description, unit, quantity, rate and amount columns and a totals row."
)

_PPTX = (
    "Schema for spec (artifact_type \"pptx\"):\n"
    "{{\"artifact_type\": \"pptx\", \"title\": str,\n"
    " \"slides\": [ one or more of:\n"
    "   {{\"type\": \"title\", \"title\": str, \"subtitle\": str|null}},\n"
    "   {{\"type\": \"section\", \"title\": str, \"subtitle\": str|null}},\n"
    "   {{\"type\": \"bullets\", \"title\": str, \"bullets\": [str, ...], \"notes\": str|null}},\n"
    "   {{\"type\": \"table\", \"title\": str, \"table\": {{\"headers\": [...], \"rows\": [[...], ...]}}, \"notes\": str|null}} ] }}\n"
    f"Rules: the first slide must be a title slide. At most {LIMITS['pptx_bullets_per_slide']} bullets per slide and "
    f"{LIMITS['pptx_bullet_chars']} characters per bullet; never put paragraphs on slides, put detail in \"notes\". "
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
