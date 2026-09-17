from dataclasses import dataclass, field
from enum import StrEnum


class TaskCategory(StrEnum):
    GENERAL = "general"
    WRITING = "writing"
    DOCUMENT = "document"
    CODING = "coding"
    REASONING = "reasoning"
    ANALYSIS = "analysis"
    PROFESSIONAL_WRITING = "professional_writing"
    CONSTRUCTION = "construction"
    ESTIMATING_QS = "estimating_qs"
    ARCHITECTURE_DESIGN = "architecture_design"
    DOCUMENT_ANALYSIS = "document_analysis"
    EXCEL_DATA = "excel_data"
    VISION = "vision"
    COMPLEX_REASONING = "complex_reasoning"
    CODING_AUTOMATION = "coding_automation"
    DOCUMENT_GENERATION = "document_generation"
    ARTIFACT_EDITING = "artifact_editing"


class Modality(StrEnum):
    TEXT = "text"
    IMAGE_GENERATION = "image_generation"
    IMAGE_EDITING = "image_editing"
    IMAGE_ANALYSIS = "image_analysis"


@dataclass(frozen=True)
class Classification:
    category: TaskCategory
    reason: str
    word_count: int


@dataclass(frozen=True)
class ModalityClassification:
    modality: Modality
    reason: str


@dataclass(frozen=True)
class RoutingDecision:
    category: TaskCategory
    selected_model: str
    fallback_model: str
    reason: str
    modality: Modality = Modality.TEXT
    category_confidence: float = 0.0
    complexity: dict = field(default_factory=dict)
    dynamic_weights: dict[str, float] = field(default_factory=dict)
    candidates: tuple[dict, ...] = ()
    evidence_basis: str | None = None
    evidence_sample_size: int = 0
    evidence_confidence: str = "none"
    specialist_override: str | None = None
    intelligent_routing: bool = False
    router_version: str = "v1"
    policy_version: str | None = None
    score_margin: float | None = None
    modality_guard: str | None = None
