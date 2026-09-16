"""Explicit artifact intent detection.

V1 requires an explicit creation verb *and* an explicit artifact noun in the
latest user message. Talking about spreadsheets, reports or presentations
without asking for a file must not trigger generation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

CREATE_VERBS = (
    r"(?:create|generate|make|build|produce|prepare|draft|write|export|turn|convert|put|give|need|want|"
    r"save|download|compile|assemble)"
)
_NOUNS = {
    "xlsx": r"(?:excel(?:\s+(?:file|sheet|workbook|spreadsheet|table))?|spreadsheet|workbook|xlsx|\.xlsx)",
    "docx": r"(?:word(?:\s+(?:file|document|doc|report))?|docx|\.docx|word document)",
    "pptx": r"(?:powerpoint(?:\s+(?:file|presentation|deck|slides))?|pptx|\.pptx|slide\s*deck|presentation|slides)",
}
_CREATE_NEAR_NOUN = {
    kind: re.compile(rf"\b{CREATE_VERBS}\b[^.?!\n]{{0,80}}?\b{noun}\b", re.IGNORECASE)
    for kind, noun in _NOUNS.items()
}
_NOUN_THEN_REQUEST = {
    kind: re.compile(
        rf"\b(?:as|into|in|to)\s+(?:an?\s+|the\s+)?{noun}\b|"
        rf"\b{noun}\b[^.?!\n]{{0,40}}?\b(?:please|for me|of this|from this|with this)\b",
        re.IGNORECASE,
    )
    for kind, noun in _NOUNS.items()
}
_NEGATIVE = re.compile(
    r"\b(?:how (?:do|can|to)|what is|explain|describe|why|open|read|analy[sz]e|review|summari[sz]e|"
    r"check|fix|debug|formula for|difference between|compare)\b",
    re.IGNORECASE,
)
_FILE_REFERENCE = re.compile(r"\b(?:this|the|my|attached)\s+(?:excel|spreadsheet|word|document|powerpoint|presentation)\b", re.IGNORECASE)
# "presentation"/"slides" alone are weaker nouns; require the explicit pptx form
# or a creation verb very close to them.
_WEAK_PPTX = re.compile(r"\b(?:presentation|slides)\b", re.IGNORECASE)
_STRONG_PPTX = re.compile(r"\b(?:powerpoint|pptx|\.pptx|slide\s*deck)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ArtifactIntent:
    artifact: bool
    artifact_type: str | None
    reason: str

    def as_dict(self) -> dict:
        return {"artifact": self.artifact, "artifact_type": self.artifact_type, "reason": self.reason}


def detect_artifact_intent(prompt: str) -> ArtifactIntent:
    text = " ".join((prompt or "").split())
    if not text:
        return ArtifactIntent(False, None, "empty prompt")
    if len(text) > 6000:
        text = text[:6000]

    matches: list[tuple[int, str]] = []
    for kind, pattern in _CREATE_NEAR_NOUN.items():
        found = pattern.search(text)
        if found:
            if kind == "pptx" and not _STRONG_PPTX.search(found.group(0)):
                # "make a presentation about X" is explicit enough only when the
                # noun is directly the object of the creation verb.
                if not re.search(rf"\b{CREATE_VERBS}\s+(?:an?\s+|the\s+|\d+\s+)?(?:short\s+|brief\s+|quick\s+)?(?:presentation|slides)\b", found.group(0), re.IGNORECASE):
                    continue
            matches.append((found.start(), kind))
    for kind, pattern in _NOUN_THEN_REQUEST.items():
        found = pattern.search(text)
        if found and not any(k == kind for _, k in matches):
            if kind == "pptx" and not _STRONG_PPTX.search(found.group(0)):
                continue
            matches.append((found.start(), kind))

    if not matches:
        return ArtifactIntent(False, None, "no explicit artifact request")

    # A question about an existing file ("analyze this excel") is not a request
    # to create one unless a creation verb is also present near the noun.
    matches.sort()
    kind = matches[0][1]
    if _NEGATIVE.search(text[: matches[0][0]]):
        return ArtifactIntent(False, None, "request discusses or analyses a file rather than creating one")
    if _FILE_REFERENCE.search(text) and not _CREATE_NEAR_NOUN[kind].search(text):
        return ArtifactIntent(False, None, "request references an existing file")
    return ArtifactIntent(True, kind, f"explicit {kind} creation request")
