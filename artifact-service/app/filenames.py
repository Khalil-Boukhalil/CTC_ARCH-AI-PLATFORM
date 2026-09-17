"""Server-controlled filenames. Model text is only used as an *input* to a slug."""
from __future__ import annotations

import re
import unicodedata

MAX_STEM = 60
_FORBIDDEN = re.compile(r"[^A-Za-z0-9._-]+")
_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10)),
}


def slugify(text: str, fallback: str = "artifact") -> str:
    """Build a safe ASCII stem: no path separators, no traversal, no reserved names."""
    normalized = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    normalized = normalized.replace("/", " ").replace("\\", " ").replace(":", " ")
    while ".." in normalized:
        normalized = normalized.replace("..", " ")
    stem = _FORBIDDEN.sub("_", normalized).strip("._-")
    stem = re.sub(r"_{2,}", "_", stem)
    stem = re.sub(r"\.{2,}", ".", stem).strip(".")
    if not stem or stem.casefold() in _RESERVED or set(stem) <= {".", "_", "-"}:
        stem = fallback
    return stem[:MAX_STEM].rstrip("._-") or fallback


def build_filename(title: str, artifact_type: str) -> str:
    if artifact_type not in ("docx", "xlsx", "pptx"):
        raise ValueError("unsupported artifact type")
    return f"{slugify(title)}.{artifact_type}"


def build_versioned_filename(source_name: str, artifact_type: str, version: int) -> str:
    if artifact_type not in ("docx", "xlsx", "pptx") or version < 2:
        raise ValueError("invalid artifact version")
    stem = re.sub(r"_v\d+$", "", str(source_name or "").rsplit(".", 1)[0], flags=re.IGNORECASE)
    return f"{slugify(stem)}_v{version}.{artifact_type}"


def is_safe_filename(name: str) -> bool:
    """Defensive check used before handing a name to any storage layer."""
    return (
        bool(name)
        and name == name.strip()
        and "/" not in name and "\\" not in name
        and ".." not in name
        and not name.startswith(".")
        and _FORBIDDEN.search(name) is None
        and len(name) <= MAX_STEM + 5
    )
