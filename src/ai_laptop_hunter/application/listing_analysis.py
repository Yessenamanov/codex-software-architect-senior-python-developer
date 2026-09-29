"""Combine textual, OCR, and curated evidence for one listing without guessing."""

from __future__ import annotations

from dataclasses import dataclass

from ai_laptop_hunter.application.analyzer import EvidenceFirstAnalyzer
from ai_laptop_hunter.domain.condition_evidence import ConditionEvidence, ConditionEvidenceExtractor
from ai_laptop_hunter.domain.evidence import AnalysisResult
from ai_laptop_hunter.domain.knowledge import KnowledgeBase, LaptopKnowledge
from ai_laptop_hunter.domain.listings import ListingDetails
from ai_laptop_hunter.domain.ocr import OcrDocument


@dataclass(frozen=True, slots=True)
class ListingAnalysis:
    """All explicitly derived facts and any matching curated knowledge record."""

    extracted: AnalysisResult
    knowledge: LaptopKnowledge | None
    knowledge_schema_version: str
    condition: ConditionEvidence


class ListingAnalysisService:
    """Coordinate pure analysis components while preserving source provenance."""

    def __init__(self, analyzer: EvidenceFirstAnalyzer, knowledge_base: KnowledgeBase) -> None:
        self._analyzer = analyzer
        self._knowledge_base = knowledge_base
        self._condition = ConditionEvidenceExtractor()

    def analyze(self, listing: ListingDetails, ocr: OcrDocument) -> ListingAnalysis:
        """Analyze known source text and return unknowns rather than inferred values."""
        extracted = self._analyzer.analyze(
            title=listing.title,
            description=listing.description,
            ocr_text=ocr.text or None,
        )
        searchable_text = "\n".join(
            part for part in (listing.title, listing.description, ocr.text) if part
        )
        return ListingAnalysis(
            extracted=extracted,
            knowledge=self._knowledge_base.find_in_text(searchable_text),
            knowledge_schema_version=self._knowledge_base.schema_version,
            condition=self._condition.extract(
                title=listing.title, description=listing.description, ocr_text=ocr.text
            ),
        )
