"""Private source truth never inherits legacy market or automatic seller gates."""

from __future__ import annotations

import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from test_deal_evaluation_persistence import (
    NOW,
    ROOT,
    _condition_analysis,
    _insert,
    _link_seller,
    _service,
    _setup,
)

from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.application.market_summary import ObserveMarketSummary
from ai_laptop_hunter.application.personalization_features import (
    InvalidPersonalizationEvidence,
    extract_personalization_features,
)
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary
from ai_laptop_hunter.infrastructure.knowledge_base.json_file import load_knowledge_base
from ai_laptop_hunter.infrastructure.migrations.runner import apply_migrations
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog


def test_real_v15_upgrade_preserves_history_but_requires_private_reobservation(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "v15.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
    migrations = ROOT / "src/ai_laptop_hunter/infrastructure/migrations"
    for migration in sorted(migrations.glob("*.sql")):
        if migration.name.startswith("0016_"):
            break
        connection.executescript(migration.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (migration.name,))
        connection.commit()
    _insert(connection, "legacy", price=90000, detail=True)
    connection.execute(
        """INSERT INTO price_history (listing_id, observed_at, previous_price_minor,
             new_price_minor, currency_code, change_percent)
           VALUES ('legacy', '2026-10-01', 140000, 130000, 'KZT', -7.14)"""
    )
    connection.commit()
    before = {
        table: connection.execute(f"SELECT * FROM {table}").fetchall()
        for table in ("listing_snapshots", "price_history")
    }
    apply_migrations(connection)
    assert connection.execute("SELECT source_scope FROM market_summaries").fetchone() == (
        "legacy_unverified",
    )
    market = SQLiteMarketSummaryRepository(connection)
    evaluations = SQLiteDealEvaluationRepository(connection)
    assert market.comparables_in_city("ekibastuz") == ()
    assert market.candidate("legacy") is None
    assert evaluations.current_inputs(("Экибастуз",)) == ()
    for table, rows in before.items():
        assert connection.execute(f"SELECT * FROM {table}").fetchall() == rows
    apply_migrations(connection)
    connection.close()
    connection = initialize_database(database_path)
    assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone() == (16,)
    connection.execute(
        "UPDATE market_summaries SET source_scope = 'private_verified', last_run_id = 'private-run'"
    )
    connection.commit()
    assert len(SQLiteMarketSummaryRepository(connection).comparables_in_city("ekibastuz")) == 1
    assert len(SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",))) == 1
    assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    connection.close()


def test_private_migration_rollback_before_registry_commit_is_restart_safe(tmp_path: Path) -> None:
    database_path = tmp_path / "interrupted-upgrade.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
    migrations = ROOT / "src/ai_laptop_hunter/infrastructure/migrations"
    private_migration = migrations / "0016_private_market_provenance.sql"
    for migration in sorted(migrations.glob("*.sql")):
        if migration == private_migration:
            break
        connection.executescript(migration.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (migration.name,))
        connection.commit()
    connection.executescript(private_migration.read_text(encoding="utf-8"))
    assert connection.in_transaction
    # A process exit before the runner's registry write cannot leave half an upgrade.
    connection.close()
    connection = initialize_database(database_path)
    try:
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone() == (16,)
        assert "source_scope" in {
            row[1] for row in connection.execute("PRAGMA table_info(market_summaries)")
        }
        apply_migrations(connection)
    finally:
        connection.close()


def test_private_commercial_seller_remains_hot_and_notification_eligible(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "private.sqlite3")
    try:
        _setup(connection)
        seller_id = _link_seller(connection, "target")
        snapshot_id = connection.execute(
            "SELECT current_snapshot_id FROM advertisements WHERE listing_id = 'target'"
        ).fetchone()[0]
        _condition_analysis(connection, snapshot_id, "полностью исправен")
        connection.execute(
            "UPDATE sellers SET seller_type = 'commercial', commercial_score = 100, "
            "commercial_confidence = 1 WHERE internal_id = ?", (seller_id,),
        )
        connection.execute("UPDATE advertisements SET eligibility_status = 'filtered_commercial'")
        connection.commit()
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        evaluation = connection.execute(
            "SELECT eligible, band, seller_risk, provenance_json FROM deal_evaluations"
        ).fetchone()
        assert evaluation[:3] == (1, "hot", "low")
        frozen = json.loads(evaluation[3])["evaluation_evidence"]
        assert frozen["seller"] == {
            "risk": "low", "risk_source": "private_verified", "seller_type": None,
            "commercial_score": None, "commercial_confidence": None, "confidence_threshold": None,
        }
        assert service.reconcile_notifications(NOW)
        repository = SQLiteDealEvaluationRepository(connection)
        assert repository.count_opportunities("hot") == 1
        notifications = SQLiteNotificationRepository(connection)
        assert len(notifications.list_pending_windows()) == 1
        assert len(notifications.list_pending_telegram()) == 1
        # Automatic behavior changes do not even change the deterministic input fingerprint.
        connection.execute("UPDATE sellers SET seller_type = 'private', commercial_score = 0")
        connection.commit()
        assert not service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        # An explicit owner blacklist remains authoritative, and whitelist overrides it.
        connection.execute("UPDATE sellers SET blacklist_status = 1")
        connection.commit()
        assert repository.count_opportunities("hot") == 0
        assert notifications.list_pending_telegram() == []
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert connection.execute(
            "SELECT eligible FROM deal_evaluations ORDER BY id DESC LIMIT 1"
        ).fetchone() == (0,)
        connection.execute("UPDATE sellers SET whitelist_status = 1")
        connection.commit()
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert repository.count_opportunities("hot") == 1
        assert connection.execute(
            "SELECT commercial_score, blacklist_status FROM sellers"
        ).fetchone() == (0, 1)
    finally:
        connection.close()


def test_private_feature_extractor_rejects_reintroduced_seller_heuristics(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "features.sqlite3")
    try:
        _setup(connection)
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        cursor = connection.execute("SELECT * FROM deal_evaluations")
        row = dict(zip((item[0] for item in cursor.description), cursor.fetchone(), strict=True))
        evidence = json.loads(row["provenance_json"])["evaluation_evidence"]
        features = extract_personalization_features(row, evidence)
        assert features.seller_risk == "low"
        assert features.commercial_score is None
        assert features.commercial_confidence is None
        assert features.seller_type is None
        evidence["seller"]["commercial_score"] = 99
        with pytest.raises(InvalidPersonalizationEvidence, match="nonneutral_private"):
            extract_personalization_features(row, evidence)
    finally:
        connection.close()


def test_legacy_reobservation_does_not_promote_an_old_hot_evaluation(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "stale.sqlite3")
    try:
        from test_deal_hot_notifications_stage4b import _evaluation, _listing

        _listing(connection)
        # Old evaluator's Hot result has no private source proof.
        _evaluation(connection, "hot", private_verified=False)
        repository = SQLiteDealEvaluationRepository(connection)
        assert repository.count_opportunities("hot") == 0
        assert not repository.reconcile_hot_notifications(NOW)
        new_hot = _evaluation(connection, "hot")
        assert repository.reconcile_hot_notifications(NOW)
        pending = SQLiteNotificationRepository(connection).list_pending_telegram()
        assert pending[0].deal_evaluation_id == new_hot
    finally:
        connection.close()


def test_explicit_business_mismatch_revokes_private_evidence_without_deleting_history(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "scope-mismatch.sqlite3")
    try:
        _setup(connection)
        service = _service(connection)
        service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        before = connection.execute("SELECT * FROM listing_snapshots").fetchall()
        market = SQLiteMarketSummaryRepository(connection)
        market.invalidate_private_scope("target")
        assert market.candidate("target") is None
        assert all(item.listing_id != "target" for item in market.comparables_in_city("ekibastuz"))
        assert SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",)) == ()
        assert connection.execute("SELECT * FROM listing_snapshots").fetchall() == before
        assert connection.execute("SELECT COUNT(*) FROM deal_evaluations").fetchone() == (1,)
    finally:
        connection.close()


def test_private_detail_analysis_and_listing_counts_ignore_automatic_gate(tmp_path: Path) -> None:
    from ai_laptop_hunter.domain.observations import ListingObservation
    from ai_laptop_hunter.domain.sellers import SellerEligibility
    from ai_laptop_hunter.infrastructure.repositories.analysis_jobs import (
        SQLiteAnalysisJobRepository,
    )
    from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
    from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository

    connection = initialize_database(tmp_path / "private-queue.sqlite3")
    try:
        _insert(connection, "target", price=100000)
        connection.execute("UPDATE advertisements SET eligibility_status = 'filtered_commercial'")
        connection.commit()
        listings = SQLiteListingRepository(connection)
        result = listings.record_observation(ListingObservation(
            listing_id="target", source_url="https://www.olx.kz/d/target",
            title="Laptop", description="Private detail", price_minor=100000,
            currency_code="KZT", location_text="Экибастуз", published_at_text=None,
            photo_urls=(), observed_at=NOW,
            eligibility_status=SellerEligibility.FILTERED_COMMERCIAL,
        ))
        assert result.created_snapshot
        job = SQLiteAnalysisJobRepository(connection).claim_next(NOW)
        assert job is not None and job.snapshot_id == result.snapshot_id
        assert listings.count_current("eligible") == 1
        assert listings.count_current("filtered") == 0
        stats = SQLiteDashboardRepository(connection).statistics()
        assert stats.listings_eligible == 1 and stats.listings_filtered == 0
        connection.execute("UPDATE advertisements SET eligibility_status = 'filtered_blacklist'")
        connection.commit()
        assert listings.count_current("eligible") == 0
        assert listings.count_current("filtered") == 1
    finally:
        connection.close()


def test_newer_accepted_detail_price_is_used_in_exact_current_evaluation(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "accepted-price.sqlite3")
    try:
        _setup(connection)
        market = SQLiteMarketSummaryRepository(connection)
        observer = ObserveMarketSummary(
            market, load_hardware_catalog(ROOT / "resources/hardware_catalog.v1.json"),
            load_knowledge_base(ROOT / "resources/knowledge_base.json"),
        )
        summary = ListingSummary(
            "target", "https://www.olx.kz/d/obyavlenie/x-IDtarget.html",
            "Dell Latitude 7420 Intel Core i5-1135G7 Intel Iris Xe 16 GB RAM 512 GB SSD",
            "100 000 тг.", "Экибастуз", None,
        )
        observer.execute(
            summary,
            observed_at=NOW, run_id="private-run", source_parser_version="verified-fixture",
            search_minimum_price_minor=None, search_maximum_price_minor=None,
            search_bounds_known=True, source_scope="private_verified",
        )
        IngestOlxListing(SQLiteListingRepository(connection)).execute(
            summary,
            ListingDetails(
                "target", summary.source_url, summary.title, "90 000 тг.",
                "Current detail", None, (),
            ),
            NOW + timedelta(seconds=1),
        )
        observer.reconcile_accepted_detail("target", "private-run", "90 000 тг.")
        inputs = SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",))
        assert inputs[0].asking_price_minor == 90000
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        frozen = json.loads(connection.execute(
            "SELECT provenance_json FROM deal_evaluations"
        ).fetchone()[0])["evaluation_evidence"]
        assert frozen["candidate"]["asking_price_minor"] == 90000
        item = next(item for item in SQLiteRatingFeedbackRepository(connection).list_candidates()
                    if item.listing_id == "target")
        assert item.can_label and item.asking_price_minor == 90000
        with pytest.raises(SourceContractError, match="no current verified"):
            observer.reconcile_accepted_detail("target", "stale-run", "80 000 тг.")
        assert market.comparables_in_city("ekibastuz")[-1].price_minor == 90000
        observer.invalidate_private_scope("target")
        with pytest.raises(SourceContractError, match="no current verified"):
            observer.reconcile_accepted_detail("target", "private-run", "80 000 тг.")
        assert connection.execute(
            "SELECT asking_price_minor, source_scope FROM market_summaries "
            "WHERE listing_id='target'"
        ).fetchone() == (90000, "legacy_unverified")
    finally:
        connection.close()
