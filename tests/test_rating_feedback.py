from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    LabelReason,
    ListingLabel,
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_feedback_keeps_events_and_uses_latest_label_for_progress(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    listings = SQLiteListingRepository(connection)
    listings.record_observation(_observation("first"))
    listings.record_observation(_observation("second"))
    repository = SQLiteRatingFeedbackRepository(connection)

    repository.record(
        "first",
        ListingLabel.POTENTIAL,
        LabelReason.PRICE,
        "Сначала показалось интересным",
        labelled_at=datetime(2026, 9, 1, tzinfo=UTC),
    )
    repository.record(
        "first",
        ListingLabel.HOT,
        LabelReason.HARDWARE,
        "Проверил характеристики",
        labelled_at=datetime(2026, 9, 2, tzinfo=UTC),
    )

    items = {item.listing_id: item for item in repository.list_candidates()}
    progress = repository.progress()
    event_count = connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone()[0]
    connection.close()

    assert items["first"].label is ListingLabel.HOT
    assert items["first"].reason is LabelReason.HARDWARE
    assert items["first"].notes == "Проверил характеристики"
    assert items["second"].label is None
    assert progress.eligible_total == 2
    assert progress.labelled_total == 1
    assert (progress.hot, progress.potential, progress.ordinary, progress.bad) == (1, 0, 0, 0)
    assert event_count == 2


def test_feedback_rejects_filtered_listing(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    SQLiteListingRepository(connection).record_observation(_observation("filtered"))
    connection.execute(
        "UPDATE advertisements SET eligibility_status = 'filtered_commercial' "
        "WHERE listing_id = 'filtered'"
    )
    connection.commit()

    with pytest.raises(ValueError, match="seller-eligible"):
        SQLiteRatingFeedbackRepository(connection).record(
            "filtered", ListingLabel.BAD, LabelReason.SELLER
        )

    assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    connection.close()


def _observation(listing_id: str) -> ListingObservation:
    return ListingObservation(
        listing_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
        title=f"Laptop {listing_id}",
        description="Verified source text",
        price_minor=100_000,
        currency_code="KZT",
        location_text="Алматы",
        published_at_text="Сегодня",
        photo_urls=("https://example.invalid/photo.jpg",),
        observed_at=datetime(2026, 9, 1, tzinfo=UTC),
    )
