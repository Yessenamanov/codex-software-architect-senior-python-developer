"""Analyze one durable listing snapshot and retain only structured evidence."""

from __future__ import annotations

from datetime import datetime

from ai_laptop_hunter.application.listing_analysis import ListingAnalysis, ListingAnalysisService
from ai_laptop_hunter.domain.analysis import AnalysisRecord
from ai_laptop_hunter.domain.listings import ListingDetails
from ai_laptop_hunter.domain.ocr import OcrDocument
from ai_laptop_hunter.infrastructure.repositories.analysis import SQLiteAnalysisRepository

ANALYZER_VERSION = "evidence-first-v4-condition-rules-v2"
UNRATED_VERSION = "unrated-pending-labelled-policy"


class AnalyzeListingSnapshot:
    """Run deterministic extraction and persist it without inventing rating confidence."""

    def __init__(
        self,
        analysis_service: ListingAnalysisService,
        repository: SQLiteAnalysisRepository,
    ) -> None:
        self._analysis_service = analysis_service
        self._repository = repository

    def execute(
        self,
        listing: ListingDetails,
        snapshot_id: int,
        ocr: OcrDocument,
        completed_at: datetime,
    ) -> tuple[int, ListingAnalysis]:
        result = self._analysis_service.analyze(listing, ocr)
        run_id = self._repository.record(
            AnalysisRecord(
                listing_id=listing.source_id,
                snapshot_id=snapshot_id,
                analyzer_version=ANALYZER_VERSION,
                rating_version=UNRATED_VERSION,
                completed_at=completed_at,
                extracted=result.extracted,
                knowledge=result.knowledge,
                knowledge_schema_version=result.knowledge_schema_version,
                ocr_character_count=len(ocr.text),
                condition=result.condition,
            )
        )
        return run_id, result
