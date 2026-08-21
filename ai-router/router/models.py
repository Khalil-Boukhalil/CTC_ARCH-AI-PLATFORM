from dataclasses import dataclass
from enum import StrEnum


class TaskCategory(StrEnum):
    GENERAL = "general"
    WRITING = "writing"
    DOCUMENT = "document"
    CODING = "coding"
    REASONING = "reasoning"
    ANALYSIS = "analysis"


@dataclass(frozen=True)
class Classification:
    category: TaskCategory
    reason: str
    word_count: int


@dataclass(frozen=True)
class RoutingDecision:
    category: TaskCategory
    selected_model: str
    fallback_model: str
    reason: str

