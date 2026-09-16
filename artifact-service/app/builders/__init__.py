"""Trusted renderers: a validated spec in, real Office bytes out."""
from __future__ import annotations

from ..schema import DocxSpec, PptxSpec, XlsxSpec
from .docx_builder import build_docx
from .pptx_builder import build_pptx
from .xlsx_builder import build_xlsx


def build(spec) -> bytes:
    if isinstance(spec, DocxSpec):
        return build_docx(spec)
    if isinstance(spec, XlsxSpec):
        return build_xlsx(spec)
    if isinstance(spec, PptxSpec):
        return build_pptx(spec)
    raise TypeError(f"unsupported spec type {type(spec).__name__}")


__all__ = ["build", "build_docx", "build_xlsx", "build_pptx"]
