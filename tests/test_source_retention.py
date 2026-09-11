from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_laptop_hunter.application.source_retention import SourceRetentionService
from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_retention_redacts_only_expired_sources_and_preserves_derived_history(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation("old", 100_000, datetime(2026, 1, 1, tzinfo=UTC)))
    repository.record_observation(_observation("old", 90_000, datetime(2026, 1, 2, tzinfo=UTC)))
    repository.record_observation(
        _observation("recent", 110_000, datetime(2026, 5, 15, tzinfo=UTC))
    )
    connection.execute(
        "UPDATE advertisements SET cpu = 'i5-1135G7', ram_gb = 16 WHERE listing_id = 'old'"
    )
    connection.commit()
    before_hashes = connection.execute(
        "SELECT content_hash FROM listing_snapshots WHERE listing_id = 'old' ORDER BY id"
    ).fetchall()
    service = SourceRetentionService(connection, enabled=True, source_evidence_days=90)

    result = service.redact_expired(now=datetime(2026, 6, 1, tzinfo=UTC))

    old = connection.execute(
        "SELECT source_url, title, description, current_price_minor, cpu, ram_gb, "
        "source_redacted_at FROM advertisements WHERE listing_id = 'old'"
    ).fetchone()
    recent = connection.execute(
        "SELECT source_url, title, source_redacted_at FROM advertisements "
        "WHERE listing_id = 'recent'"
    ).fetchone()
    snapshots = connection.execute(
        "SELECT title, description, photo_urls_json, source_redacted_at, content_hash "
        "FROM listing_snapshots WHERE listing_id = 'old' ORDER BY id"
    ).fetchall()
    price_history = connection.execute(
        "SELECT previous_price_minor, new_price_minor FROM price_history WHERE listing_id = 'old'"
    ).fetchall()
    connection.close()

    assert (result.listings_redacted, result.snapshots_redacted) == (1, 2)
    assert old[:6] == (
        "redacted://olx/old",
        "[удалено по сроку хранения]",
        None,
        90_000,
        "i5-1135G7",
        16,
    )
    assert old[6] is not None
    assert recent == (
        "https://www.olx.kz/d/obyavlenie/example-IDrecent.html",
        "Laptop recent",
        None,
    )
    assert all(row[:3] == ("[удалено по сроку хранения]", None, "[]") for row in snapshots)
    assert [row[4] for row in snapshots] == [row[0] for row in before_hashes]
    assert price_history == [(100_000, 90_000)]


def test_retention_is_disabled_until_policy_gate_and_reobservation_restores_source(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    repository = SQLiteListingRepository(connection)
    old = _observation("old", 100_000, datetime(2026, 1, 1, tzinfo=UTC))
    repository.record_observation(old)

    with pytest.raises(ConfigurationError, match="OLX"):
        SourceRetentionService(connection, enabled=False, source_evidence_days=90).redact_expired(
            now=datetime(2026, 6, 1, tzinfo=UTC)
        )

    SourceRetentionService(connection, enabled=True, source_evidence_days=90).redact_expired(
        now=datetime(2026, 6, 1, tzinfo=UTC)
    )
    repository.record_observation(_observation("old", 100_000, datetime(2026, 6, 2, tzinfo=UTC)))
    current = connection.execute(
        "SELECT source_url, title, description, source_redacted_at FROM advertisements"
    ).fetchone()
    snapshot = connection.execute(
        "SELECT title, description, photo_urls_json, source_redacted_at FROM listing_snapshots"
    ).fetchone()
    connection.close()

    assert current == (
        "https://www.olx.kz/d/obyavlenie/example-IDold.html",
        "Laptop old",
        "Verified source text",
        None,
    )
    assert snapshot == (
        "Laptop old",
        "Verified source text",
        '["https://example.invalid/photo.jpg"]',
        None,
    )


def _observation(listing_id: str, price: int, observed_at: datetime) -> ListingObservation:
    return ListingObservation(
        listing_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
        title=f"Laptop {listing_id}",
        description="Verified source text",
        price_minor=price,
        currency_code="KZT",
        location_text="Алматы",
        published_at_text="Сегодня",
        photo_urls=("https://example.invalid/photo.jpg",),
        observed_at=observed_at,
    )
