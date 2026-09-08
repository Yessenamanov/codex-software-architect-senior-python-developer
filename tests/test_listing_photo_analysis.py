from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.application.analysis_persistence import AnalyzeListingSnapshot
from ai_laptop_hunter.application.analyzer import EvidenceFirstAnalyzer
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.application.listing_analysis import ListingAnalysisService
from ai_laptop_hunter.application.listing_photo_analysis import AnalyzeListingPhotos
from ai_laptop_hunter.domain.knowledge import KnowledgeBase
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary
from ai_laptop_hunter.domain.ocr import OcrDocument, OcrLine
from ai_laptop_hunter.infrastructure.olx.photos import OlxPhotoDownloader, PhotoDownloadLimits
from ai_laptop_hunter.infrastructure.repositories.analysis import SQLiteAnalysisRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database

PHOTO_URL = "https://frankfurt.apollo.olxcdn.com/v1/files/one-KZ/image"


class _PhotoFetcher:
    def fetch(self, url: str, *, max_bytes: int, timeout_seconds: float) -> tuple[bytes, str]:
        return b"\xff\xd8\xfffixture", "image/jpeg"


class _RecordingOcr:
    def __init__(self) -> None:
        self.paths: tuple[Path, ...] = ()

    def recognize(self, image_paths: tuple[Path, ...]) -> OcrDocument:
        self.paths = image_paths
        assert len(image_paths) == 1
        assert image_paths[0].read_bytes() == b"\xff\xd8\xfffixture"
        return OcrDocument(
            lines=(OcrLine("16 GB RAM 512 GB SSD", 0.98, image_index=1),),
            image_count=1,
        )


def test_pipeline_deletes_photos_after_ocr_and_persists_only_structured_evidence(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    listings = SQLiteListingRepository(connection)
    details = ListingDetails(
        source_id="listing1",
        source_url="https://www.olx.kz/d/obyavlenie/example-IDlisting1.html",
        title="Example laptop",
        price_text="100 000 тг.",
        description=None,
        published_at_text="Today",
        photo_urls=(PHOTO_URL,),
    )
    observation = IngestOlxListing(listings).execute(
        ListingSummary(
            source_id=details.source_id,
            source_url=details.source_url,
            title=details.title,
            price_text=details.price_text,
            location_date_text="Example city",
            image_url=None,
        ),
        details,
        datetime(2026, 9, 8, 9, 0, tzinfo=UTC),
    )
    ocr = _RecordingOcr()
    pipeline = AnalyzeListingPhotos(
        OlxPhotoDownloader(
            tmp_path / "photo-cache",
            PhotoDownloadLimits(
                max_images=1,
                max_bytes_per_image=1024,
                max_total_bytes=1024,
                timeout_seconds=1,
            ),
            _PhotoFetcher(),
        ),
        ocr,
        AnalyzeListingSnapshot(
            ListingAnalysisService(
                EvidenceFirstAnalyzer(), KnowledgeBase(schema_version="1", records=())
            ),
            SQLiteAnalysisRepository(connection),
        ),
    )

    run_id, result = pipeline.execute(
        details, observation.snapshot_id, datetime(2026, 9, 8, 9, 1, tzinfo=UTC)
    )

    assert run_id > 0
    assert result.extracted.value_for("ram_gb") == "16"
    assert ocr.paths and all(not path.exists() for path in ocr.paths)
    assert connection.execute(
        "SELECT ram_gb, ssd_gb, ocr_character_count FROM advertisements"
    ).fetchone() == (16, 512, len("16 GB RAM 512 GB SSD"))
    connection.close()
