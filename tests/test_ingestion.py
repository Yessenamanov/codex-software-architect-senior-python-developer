from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_ingestion_normalizes_price_and_persists_observation(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    use_case = IngestOlxListing(SQLiteListingRepository(connection))

    result = use_case.execute(_summary(), _details(), _observed_at())
    stored = connection.execute(
        "SELECT current_price_minor, currency_code, eligibility_status, eligibility_reason "
        "FROM advertisements"
    ).fetchone()
    connection.close()

    assert result.is_new_listing is True
    assert stored == (
        600_000,
        "KZT",
        "unknown_seller",
        "source supplied no stable seller identity",
    )
    assert result.snapshot_id > 0


def test_ingestion_rejects_mismatched_source_identity(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    use_case = IngestOlxListing(SQLiteListingRepository(connection))
    mismatched_details = ListingDetails(
        source_id="other-listing",
        source_url="https://www.olx.kz/d/obyavlenie/other-IDother.html",
        title="Other laptop",
        price_text="600 000 тг.",
        description=None,
        published_at_text=None,
        photo_urls=(),
    )
    try:
        use_case.execute(_summary(), mismatched_details, _observed_at())
    except SourceContractError:
        pass
    else:
        raise AssertionError("Mismatched source identities must be rejected")
    finally:
        connection.close()


def _summary() -> ListingSummary:
    return ListingSummary(
        source_id="example",
        source_url="https://www.olx.kz/d/obyavlenie/example-IDexample.html",
        title="Example laptop",
        price_text="600 000 тг.",
        location_date_text="Example city - today",
        image_url=None,
    )


def _details() -> ListingDetails:
    return ListingDetails(
        source_id="example",
        source_url="https://www.olx.kz/d/obyavlenie/example-IDexample.html",
        title="Example laptop",
        price_text="600 000 тг.",
        description="Verified description",
        published_at_text="Published today",
        photo_urls=(),
    )


def _observed_at() -> datetime:
    return datetime(2026, 8, 11, 12, 0, tzinfo=UTC)
