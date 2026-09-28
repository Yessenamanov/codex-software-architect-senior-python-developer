"""Explainable extracted facts and their source provenance."""

from dataclasses import dataclass
from enum import StrEnum

from ai_laptop_hunter.domain.hardware import CpuModel, GpuModel


class EvidenceSource(StrEnum):
    """Sources ordered by the precedence required by the SRS."""

    OCR = "ocr"
    DESCRIPTION = "description"
    TITLE = "title"


@dataclass(frozen=True, slots=True)
class ExtractedFact:
    """One explicit fact, never an inferred or default value."""

    field: str
    value: str
    source: EvidenceSource


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """Selected facts and unresolved source conflicts for one listing."""

    facts: tuple[ExtractedFact, ...]
    conflicting_fields: tuple[str, ...]
    cpu_model: CpuModel | None = None
    gpu_model: GpuModel | None = None

    def value_for(self, field: str) -> str | None:
        """Return one selected value, or unknown when no evidence exists."""
        for fact in self.facts:
            if fact.field == field:
                return fact.value
        return None
