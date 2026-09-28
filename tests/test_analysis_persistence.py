import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_laptop_hunter.application.analysis_persistence import (
    ANALYZER_VERSION,
    UNRATED_VERSION,
    AnalyzeListingSnapshot,
)
from ai_laptop_hunter.application.analyzer import EvidenceFirstAnalyzer
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.application.listing_analysis import ListingAnalysisService
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.knowledge import KnowledgeBase, LaptopKnowledge
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary
from ai_laptop_hunter.domain.ocr import OcrDocument, OcrLine
from ai_laptop_hunter.infrastructure.repositories.analysis import SQLiteAnalysisRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog


def test_analysis_is_versioned_and_updates_projection_without_invented_rating(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    listing_repository = SQLiteListingRepository(connection)
    details = _details()
    observation = IngestOlxListing(listing_repository).execute(
        _summary(), details, datetime(2026, 9, 8, 8, 0, tzinfo=UTC)
    )
    ocr = OcrDocument(
        lines=(
            OcrLine("16 GB RAM 512 GB SSD", 0.98, image_index=1),
            OcrLine("SERIAL PRIVATE-EVIDENCE", 0.95, image_index=1),
        ),
        image_count=1,
    )
    use_case = AnalyzeListingSnapshot(
        ListingAnalysisService(EvidenceFirstAnalyzer(), _knowledge_base()),
        SQLiteAnalysisRepository(connection),
    )

    run_id, result = use_case.execute(
        details, observation.snapshot_id, ocr, datetime(2026, 9, 8, 8, 1, tzinfo=UTC)
    )
    repeated_run_id, _ = use_case.execute(
        details, observation.snapshot_id, ocr, datetime(2026, 9, 8, 8, 2, tzinfo=UTC)
    )

    run = connection.execute(
        "SELECT analyzer_version, rating_version, confidence, rating, explanation_json, "
        "extracted_attributes_json FROM analysis_runs WHERE id = ?",
        (run_id,),
    ).fetchone()
    projection = connection.execute(
        "SELECT manufacturer, product_line, model, ram_gb, ssd_gb, ocr_character_count, "
        "rating, analysis_confidence FROM advertisements WHERE listing_id = 'listing1'"
    ).fetchone()
    run_count = connection.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0]
    connection.close()

    assert result.knowledge is not None
    assert repeated_run_id == run_id
    assert run_count == 1
    assert run[:4] == (ANALYZER_VERSION, UNRATED_VERSION, None, None)
    assert json.loads(run[4])["knowledge"]["schema_version"] == "fixture-v1"
    assert "PRIVATE-EVIDENCE" not in run[4]
    assert "PRIVATE-EVIDENCE" not in run[5]
    assert projection == ("Example", "Business", "One", 16, 512, len(ocr.text), None, None)


def test_analysis_rejects_snapshot_from_another_listing_without_partial_write(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    listings = SQLiteListingRepository(connection)
    first = IngestOlxListing(listings).execute(
        _summary(), _details(), datetime(2026, 9, 8, 8, 0, tzinfo=UTC)
    )
    other_details = _details(listing_id="listing2")
    IngestOlxListing(listings).execute(
        _summary(listing_id="listing2"),
        other_details,
        datetime(2026, 9, 8, 8, 0, tzinfo=UTC),
    )
    use_case = AnalyzeListingSnapshot(
        ListingAnalysisService(EvidenceFirstAnalyzer(), _knowledge_base()),
        SQLiteAnalysisRepository(connection),
    )

    with pytest.raises(PersistenceError, match="does not belong"):
        use_case.execute(
            other_details,
            first.snapshot_id,
            OcrDocument(lines=()),
            datetime(2026, 9, 8, 8, 1, tzinfo=UTC),
        )

    assert connection.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0] == 0
    connection.close()


def test_gpu_evidence_survives_versioned_analysis_persistence(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    details = replace(_details(), description="RTX 3060, Ryzen 5 7520U")
    observation = IngestOlxListing(SQLiteListingRepository(connection)).execute(
        _summary(), details, datetime(2026, 9, 8, 8, 0, tzinfo=UTC)
    )
    catalog = load_hardware_catalog(
        Path(__file__).parents[1] / "resources" / "hardware_catalog.v1.json"
    )
    use_case = AnalyzeListingSnapshot(
        ListingAnalysisService(EvidenceFirstAnalyzer(catalog), _knowledge_base()),
        SQLiteAnalysisRepository(connection),
    )
    run_id, _ = use_case.execute(
        details,
        observation.snapshot_id,
        OcrDocument(lines=()),
        datetime(2026, 9, 8, 8, 1, tzinfo=UTC),
    )
    row = connection.execute(
        "SELECT extracted_attributes_json FROM analysis_runs WHERE id = ?", (run_id,)
    ).fetchone()
    projection = connection.execute(
        "SELECT integrated_gpu, discrete_gpu FROM advertisements WHERE listing_id = 'listing1'"
    ).fetchone()
    connection.close()

    attributes = {fact["field"]: fact["value"] for fact in json.loads(row[0])["facts"]}
    assert attributes["cpu"] == "AMD Ryzen 5 7520U"
    assert attributes["gpu"] == "NVIDIA GeForce RTX 3060 Laptop"
    assert projection == (None, "NVIDIA GeForce RTX 3060 Laptop")


def test_known_integrated_gpu_updates_existing_projection_column(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    details = replace(_details(), description="Intel Iris Xe Graphics")
    observation = IngestOlxListing(SQLiteListingRepository(connection)).execute(
        _summary(), details, datetime(2026, 9, 8, 8, 0, tzinfo=UTC)
    )
    connection.execute(
        "UPDATE advertisements SET discrete_gpu = ? WHERE listing_id = 'listing1'",
        ("NVIDIA GeForce GTX 1650 Laptop",),
    )
    catalog = load_hardware_catalog(
        Path(__file__).parents[1] / "resources" / "hardware_catalog.v1.json"
    )
    use_case = AnalyzeListingSnapshot(
        ListingAnalysisService(EvidenceFirstAnalyzer(catalog), _knowledge_base()),
        SQLiteAnalysisRepository(connection),
    )
    use_case.execute(
        details,
        observation.snapshot_id,
        OcrDocument(lines=()),
        datetime(2026, 9, 8, 8, 1, tzinfo=UTC),
    )
    projection = connection.execute(
        "SELECT integrated_gpu, discrete_gpu FROM advertisements WHERE listing_id = 'listing1'"
    ).fetchone()
    connection.close()

    assert projection == ("Intel Iris Xe Graphics", "NVIDIA GeForce GTX 1650 Laptop")


def _summary(listing_id: str = "listing1") -> ListingSummary:
    return ListingSummary(
        source_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
        title="Example One laptop",
        price_text="100 000 тг.",
        location_date_text="Example city",
        image_url=None,
    )


def _details(listing_id: str = "listing1") -> ListingDetails:
    return ListingDetails(
        source_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
        title="Example One laptop",
        price_text="100 000 тг.",
        description=None,
        published_at_text="Today",
        photo_urls=(),
    )


def _knowledge_base() -> KnowledgeBase:
    return KnowledgeBase(
        schema_version="fixture-v1",
        records=(
            LaptopKnowledge(
                manufacturer="Example",
                product_line="Business",
                model="One",
                aliases=("Example One",),
                source_urls=("https://manufacturer.example/spec",),
                liquidity_label=None,
            ),
        ),
    )
