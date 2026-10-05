from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_deal_evaluation_persistence import NOW, _service, _setup

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import (
    ListingListItem,
    SQLiteListingRepository,
)
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    LabelReason,
    ListingLabel,
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.presentation.table_models import PagedTableModel


def test_repository_deduplicates_snapshots_and_records_price_history(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    first_observation = _observation(price_minor=600_000)

    first_result = repository.record_observation(first_observation)
    duplicate_result = repository.record_observation(first_observation)
    price_change_result = repository.record_observation(_observation(price_minor=540_000))

    price_history = connection.execute(
        "SELECT previous_price_minor, new_price_minor FROM price_history"
    ).fetchall()
    snapshot_count = connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone()[0]
    connection.close()

    assert first_result.is_new_listing is True
    assert first_result.created_snapshot is True
    assert duplicate_result.created_snapshot is False
    assert duplicate_result.price_changed is False
    assert price_change_result.price_changed is True
    assert snapshot_count == 2
    assert price_history == [(600_000, 540_000)]


def test_archive_hides_unavailable_listing_reversibly_and_age_cutoff_is_explicit(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "listing-archive.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(100_000, "removed-old"))
    repository.record_observation(_observation(120_000, "unknown-new"))
    repository.record_observation(_observation(130_000, "active-old"))
    connection.execute(
        "UPDATE advertisements SET status = 'removed', last_seen_at = ? "
        "WHERE listing_id = 'removed-old'",
        ("2026-01-01T00:00:00+00:00",),
    )
    connection.execute(
        "UPDATE advertisements SET status = 'unknown', last_seen_at = ? "
        "WHERE listing_id = 'unknown-new'",
        ("2026-09-01T00:00:00+00:00",),
    )
    connection.execute(
        "UPDATE advertisements SET last_seen_at = ? WHERE listing_id = 'active-old'",
        ("2026-01-01T00:00:00+00:00",),
    )
    connection.commit()

    assert repository.count_archive_candidates(
        datetime(2026, 6, 1, tzinfo=UTC)
    ) == 1
    assert repository.archive_selected_unavailable(("removed-old", "active-old")) == 1
    cutoff = datetime(2026, 6, 1, tzinfo=UTC)
    assert repository.archive_unavailable_older_than(
        cutoff, repository.archive_candidate_ids(cutoff)
    ) == 0
    cutoff = datetime(2026, 10, 1, tzinfo=UTC)
    assert repository.archive_unavailable_older_than(
        cutoff, repository.archive_candidate_ids(cutoff)
    ) == 1

    assert {item.listing_id for item in repository.list_current("all")} == {"active-old"}
    assert {item.listing_id for item in repository.list_current("archived")} == {
        "removed-old", "unknown-new",
    }
    assert repository.restore_archived(("removed-old",)) == 1
    assert {item.listing_id for item in repository.list_current("all")} == {
        "removed-old", "active-old",
    }
    assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (3,)
    assert connection.execute(
        "SELECT status FROM advertisements WHERE listing_id = 'active-old'"
    ).fetchone() == (
        "active",
    )
    assert connection.execute("SELECT COUNT(*) FROM listing_archives").fetchone() == (1,)
    connection.close()


def test_observation_reactivates_archived_listing_and_preserves_history(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "archive-reactivation.sqlite3")
    _setup(connection)
    _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
    evaluation_id = int(
        connection.execute(
            "SELECT id FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone()[0]
    )
    SQLiteRatingFeedbackRepository(connection).record(
        "target",
        evaluation_id,
        ListingLabel.POTENTIAL,
        LabelReason.HARDWARE,
        "Сохранить HUMAN историю",
        labelled_at=NOW,
    )
    repository = SQLiteListingRepository(connection)
    repository.record_observation(
        replace(
            _observation(120_000, "target"),
            observed_at=datetime(2026, 10, 1, tzinfo=UTC),
        )
    )
    connection.execute(
        "UPDATE advertisements SET status = 'removed' WHERE listing_id = 'target'"
    )
    connection.commit()
    assert repository.archive_selected_unavailable(("target",)) == 1

    original_label_events = connection.execute(
        "SELECT id, label, reason_code, notes, deal_evaluation_id "
        "FROM listing_label_events WHERE listing_id = 'target' ORDER BY id"
    ).fetchall()
    original_evaluations = connection.execute(
        "SELECT id, snapshot_id, provenance_json FROM deal_evaluations "
        "WHERE listing_id = 'target' ORDER BY id"
    ).fetchall()
    original_snapshots = connection.execute(
        "SELECT id, observed_at, content_hash, title FROM listing_snapshots "
        "WHERE listing_id = 'target' ORDER BY id"
    ).fetchall()
    original_prices = connection.execute(
        "SELECT id, observed_at, previous_price_minor, new_price_minor "
        "FROM price_history WHERE listing_id = 'target' ORDER BY id"
    ).fetchall()

    repository.record_observation(
        replace(
            _observation(110_000, "target"),
            observed_at=datetime(2026, 10, 2, tzinfo=UTC),
        )
    )

    assert connection.execute(
        "SELECT COUNT(*) FROM listing_archives WHERE listing_id = 'target'"
    ).fetchone() == (0,)
    assert connection.execute(
        "SELECT status FROM advertisements WHERE listing_id = 'target'"
    ).fetchone() == ("active",)
    assert "target" in {item.listing_id for item in repository.list_current("all")}
    assert connection.execute(
        "SELECT id, label, reason_code, notes, deal_evaluation_id "
        "FROM listing_label_events WHERE listing_id = 'target' ORDER BY id"
    ).fetchall() == original_label_events
    assert connection.execute(
        "SELECT id, snapshot_id, provenance_json FROM deal_evaluations "
        "WHERE listing_id = 'target' ORDER BY id"
    ).fetchall() == original_evaluations
    snapshot_placeholders = ",".join("?" for _ in original_snapshots)
    assert original_snapshots == connection.execute(
        f"SELECT id, observed_at, content_hash, title FROM listing_snapshots "
        f"WHERE listing_id = 'target' AND id IN ({snapshot_placeholders}) ORDER BY id",
        tuple(row[0] for row in original_snapshots),
    ).fetchall()
    price_placeholders = ",".join("?" for _ in original_prices)
    assert original_prices == connection.execute(
        f"SELECT id, observed_at, previous_price_minor, new_price_minor "
        f"FROM price_history WHERE listing_id = 'target' "
        f"AND id IN ({price_placeholders}) ORDER BY id",
        tuple(row[0] for row in original_prices),
    ).fetchall()
    connection.close()


def test_failed_partial_observation_does_not_unarchive_listing(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "archive-failed-observation.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(100_000, "target"))
    connection.execute(
        "UPDATE advertisements SET status = 'unknown' WHERE listing_id = 'target'"
    )
    connection.commit()
    assert repository.archive_selected_unavailable(("target",)) == 1
    connection.execute(
        """CREATE TRIGGER reject_target_snapshot BEFORE INSERT ON listing_snapshots
           WHEN NEW.listing_id = 'target'
           BEGIN SELECT RAISE(ABORT, 'simulated snapshot failure'); END"""
    )
    connection.commit()

    with pytest.raises(PersistenceError, match="Unable to persist listing observation"):
        repository.record_observation(_observation(90_000, "target"))

    assert connection.execute(
        "SELECT status FROM advertisements WHERE listing_id = 'target'"
    ).fetchone() == ("unknown",)
    assert connection.execute(
        "SELECT COUNT(*) FROM listing_archives WHERE listing_id = 'target'"
    ).fetchone() == (1,)
    assert repository.list_current("all") == []
    connection.close()


def test_price_history_count_matches_page_when_archived_rows_exist(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "archive-price-history.sqlite3")
    repository = SQLiteListingRepository(connection)
    for listing_id, start_price, lower_price in (
        ("archived", 100_000, 90_000),
        ("visible", 120_000, 110_000),
    ):
        repository.record_observation(_observation(start_price, listing_id))
        repository.record_observation(_observation(lower_price, listing_id))
    connection.execute(
        "UPDATE advertisements SET status = 'unknown' WHERE listing_id = 'archived'"
    )
    connection.commit()
    assert repository.archive_selected_unavailable(("archived",)) == 1

    visible_rows = repository.page_price_history(limit=10)
    assert repository.count_price_history() == len(visible_rows) == 1
    assert [row.listing_id for row in visible_rows] == ["visible"]
    connection.close()


def test_current_listing_projection_can_separate_filtered_records(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=600_000))
    connection.execute(
        "UPDATE advertisements SET eligibility_status = "
        "'filtered_blacklist', eligibility_reason = 'manual blacklist'"
    )
    connection.commit()
    repository.record_observation(_observation(price_minor=590_000))

    assert repository.list_current("eligible") == []
    filtered = repository.list_current("filtered")
    assert filtered[0].eligibility_reason == "manual blacklist"
    connection.close()


def test_opportunity_bands_exclude_filtered_and_unrated_listings(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=100_000, listing_id="hot"))
    repository.record_observation(_observation(price_minor=90_000, listing_id="potential"))
    repository.record_observation(_observation(price_minor=80_000, listing_id="filtered"))
    repository.record_observation(_observation(price_minor=70_000, listing_id="unrated"))
    connection.execute("UPDATE advertisements SET rating = 95 WHERE listing_id = 'hot'")
    connection.execute("UPDATE advertisements SET rating = 81 WHERE listing_id = 'potential'")
    connection.execute(
        "UPDATE advertisements SET rating = 99, "
        "eligibility_status = 'filtered_commercial' WHERE listing_id = 'filtered'"
    )
    connection.commit()

    assert [item.listing_id for item in repository.list_opportunities(90, 100)] == ["hot"]
    assert [item.listing_id for item in repository.list_opportunities(70, 89)] == ["potential"]
    connection.close()


def test_price_history_projection_includes_listing_context(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=100_000))
    repository.record_observation(_observation(price_minor=85_000))

    history = repository.list_price_history()

    assert len(history) == 1
    assert history[0].title == "Example laptop"
    assert history[0].previous_price_minor == 100_000
    assert history[0].new_price_minor == 85_000
    assert history[0].change_percent == -15.0
    connection.close()


def test_legacy_zero_price_does_not_divide_by_zero_or_fake_a_percent(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=0))

    result = repository.record_observation(_observation(price_minor=85_000))

    assert result.created_snapshot is True
    assert result.price_changed is False
    assert repository.count_price_history() == 0
    stored = connection.execute(
        "SELECT current_price_minor FROM advertisements WHERE listing_id = 'example-id'"
    ).fetchone()
    assert stored == (85_000,)
    connection.close()


def test_large_repository_pages_and_qt_model_are_bounded(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    rows = [
        (
            f"bulk-{index:04d}",
            f"https://www.olx.kz/d/obyavlenie/bulk-IDbulk{index:04d}.html",
            f"Laptop {index:04d}",
            100_000 + index,
            "KZT",
            "Алматы",
            "2026-09-15T00:00:00+00:00",
            f"2026-09-15T00:{index % 60:02d}:00+00:00",
            "active",
            "eligible",
        )
        for index in range(2_505)
    ]
    connection.executemany(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, current_price_minor, currency_code, location_text,
            first_seen_at, last_seen_at, status, eligibility_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    connection.commit()

    first_page = repository.page_current("all", limit=100, offset=0)
    final_page = repository.page_current("all", limit=100, offset=2_500)
    model: PagedTableModel[ListingListItem] = PagedTableModel(
        ("ID",), lambda item: (item.listing_id,)
    )
    model.replace(first_page)

    assert repository.count_current("all") == 2_505
    assert len(first_page) == 100
    assert len(final_page) == 5
    assert model.rowCount() == 100
    assert set(item.listing_id for item in first_page).isdisjoint(
        item.listing_id for item in final_page
    )
    with pytest.raises(ValueError, match="Page size"):
        repository.page_current("all", limit=501, offset=0)
    connection.close()


def test_observation_rolls_back_all_records_when_snapshot_insert_fails(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    connection.execute(
        """
        CREATE TRIGGER force_snapshot_failure
        BEFORE INSERT ON listing_snapshots
        BEGIN
            SELECT RAISE(ABORT, 'forced snapshot failure');
        END
        """
    )
    connection.commit()

    with pytest.raises(PersistenceError, match="Unable to persist listing observation"):
        repository.record_observation(_observation(price_minor=600_000))

    current_count = connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0]
    snapshot_count = connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone()[0]
    price_history_count = connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
    connection.close()

    assert (current_count, snapshot_count, price_history_count) == (0, 0, 0)


def test_observation_batch_is_atomic_and_deduplicates_on_replay(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    observations = tuple(
        _observation(price_minor=100_000 + index, listing_id=f"batch-{index}")
        for index in range(10)
    )

    created = repository.record_observations(observations)
    replayed = repository.record_observations(observations)

    counts = connection.execute(
        "SELECT (SELECT COUNT(*) FROM advertisements), "
        "(SELECT COUNT(*) FROM listing_snapshots), "
        "(SELECT COUNT(*) FROM price_history)"
    ).fetchone()
    connection.close()

    assert all(item.is_new_listing and item.created_snapshot for item in created)
    assert all(not item.is_new_listing and not item.created_snapshot for item in replayed)
    assert counts == (10, 10, 0)


def test_observation_batch_rolls_back_every_item_on_failure(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    connection.execute(
        """
        CREATE TRIGGER fail_second_batch_item
        BEFORE INSERT ON listing_snapshots
        WHEN NEW.listing_id = 'batch-fail'
        BEGIN
            SELECT RAISE(ABORT, 'forced batch failure');
        END
        """
    )
    connection.commit()

    with pytest.raises(PersistenceError, match="Unable to persist listing observation batch"):
        repository.record_observations(
            (
                _observation(price_minor=100_000, listing_id="batch-first"),
                _observation(price_minor=100_000, listing_id="batch-fail"),
            )
        )

    counts = connection.execute(
        "SELECT (SELECT COUNT(*) FROM advertisements), (SELECT COUNT(*) FROM listing_snapshots)"
    ).fetchone()
    connection.close()

    assert counts == (0, 0)


def _observation(price_minor: int, listing_id: str = "example-id") -> ListingObservation:
    return ListingObservation(
        listing_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
        title="Example laptop",
        description="Verified source text",
        price_minor=price_minor,
        currency_code="KZT",
        location_text="Example city",
        published_at_text="Published today",
        photo_urls=("https://example.invalid/photo.jpg",),
        observed_at=datetime(2026, 8, 11, 12, 0, tzinfo=UTC),
    )
