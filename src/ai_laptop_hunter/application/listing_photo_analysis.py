"""Compose temporary photo download, local OCR, analysis, and durable evidence."""

from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path
from typing import Protocol

from ai_laptop_hunter.application.analysis_persistence import AnalyzeListingSnapshot
from ai_laptop_hunter.application.listing_analysis import ListingAnalysis
from ai_laptop_hunter.domain.listings import ListingDetails
from ai_laptop_hunter.domain.ocr import OcrDocument


class TemporaryPhotoProvider(Protocol):
    def download(self, urls: tuple[str, ...]) -> AbstractContextManager[tuple[Path, ...]]: ...


class OcrRecognizer(Protocol):
    def recognize(self, image_paths: tuple[Path, ...]) -> OcrDocument: ...


class AnalyzeListingPhotos:
    """Keep images alive only while OCR runs, then persist structured analysis evidence."""

    def __init__(
        self,
        photos: TemporaryPhotoProvider,
        ocr: OcrRecognizer,
        analysis: AnalyzeListingSnapshot,
    ) -> None:
        self._photos = photos
        self._ocr = ocr
        self._analysis = analysis

    def execute(
        self,
        listing: ListingDetails,
        snapshot_id: int,
        completed_at: datetime,
    ) -> tuple[int, ListingAnalysis]:
        with self._photos.download(listing.photo_urls) as image_paths:
            ocr_document = self._ocr.recognize(image_paths)
        return self._analysis.execute(listing, snapshot_id, ocr_document, completed_at)
