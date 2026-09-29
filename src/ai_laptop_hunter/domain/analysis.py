"""Versioned, explainable analysis records ready for durable persistence."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from ai_laptop_hunter.domain.condition_evidence import ConditionEvidence
from ai_laptop_hunter.domain.evidence import AnalysisResult
from ai_laptop_hunter.domain.knowledge import LaptopKnowledge


@dataclass(frozen=True, slots=True)
class AnalysisRecord:
    """One completed extraction and optional calibrated rating for a listing snapshot."""

    listing_id: str
    snapshot_id: int
    analyzer_version: str
    rating_version: str
    completed_at: datetime
    extracted: AnalysisResult
    knowledge: LaptopKnowledge | None
    knowledge_schema_version: str
    ocr_character_count: int
    condition: ConditionEvidence | None = None
    confidence: float | None = None
    rating: int | None = None

    def __post_init__(self) -> None:
        if (
            not self.listing_id.strip()
            or isinstance(self.snapshot_id, bool)
            or not isinstance(self.snapshot_id, int)
            or self.snapshot_id < 1
        ):
            raise ValueError("Analysis record identity is invalid")
        if (
            not self.analyzer_version.strip()
            or not self.rating_version.strip()
            or not self.knowledge_schema_version.strip()
        ):
            raise ValueError("Analysis versions must not be empty")
        if self.completed_at.tzinfo is None or self.completed_at.utcoffset() is None:
            raise ValueError("Analysis completion timestamp must include a timezone")
        if (
            isinstance(self.ocr_character_count, bool)
            or not isinstance(self.ocr_character_count, int)
            or self.ocr_character_count < 0
        ):
            raise ValueError("OCR character count must not be negative")
        if self.confidence is not None and (
            isinstance(self.confidence, bool)
            or not isinstance(self.confidence, (float, int))
            or not isfinite(self.confidence)
            or not 0 <= self.confidence <= 1
        ):
            raise ValueError("Analysis confidence must be between 0 and 1")
        if self.rating is not None and (
            isinstance(self.rating, bool)
            or not isinstance(self.rating, int)
            or not 0 <= self.rating <= 100
        ):
            raise ValueError("Analysis rating must be between 0 and 100")
