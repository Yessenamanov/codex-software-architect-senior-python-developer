"""Collection summaries and frozen evaluation consumers share semantic currentness."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_collector_run import _plan, _start, _summary
from test_deal_evaluation_persistence import (
    NOW,
    ROOT,
    _condition_analysis,
    _insert,
    _link_seller,
    _service,
    _setup,
)
from test_rating_feedback import _append_test_evaluation

from ai_laptop_hunter.application.collector_run import CollectorRunCoordinator
from ai_laptop_hunter.application.deal_evaluation_refresh import RefreshDealEvaluations
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.application.market_summary import ObserveMarketSummary
from ai_laptop_hunter.application.notification_delivery import WindowsNotificationDispatcher
from ai_laptop_hunter.application.quick_sale_market import EstimateQuickSaleForListing
from ai_laptop_hunter.application.telegram_delivery import TelegramNotificationDispatcher
from ai_laptop_hunter.domain.notifications import PendingNotification
from ai_laptop_hunter.domain.personalization import ListingLabel
from ai_laptop_hunter.domain.quick_sale import QuickSaleMarketEstimator
from ai_laptop_hunter.infrastructure.knowledge_base.json_file import load_knowledge_base
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.listings import (
    ListingFilters,
    SQLiteListingRepository,
)
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    LabelReason,
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog
from ai_laptop_hunter.infrastructure.telegram.credentials import (
    TelegramCredentials,
    validated_telegram_token,
)


@pytest.mark.parametrize("same_summary", [True, False])
@pytest.mark.parametrize("terminal", ["failed", "cancelled"])
def test_failed_collector_summary_gates_all_evaluation_consumers(
    tmp_path: Path, same_summary: bool, terminal: str
) -> None:
    connection = initialize_database(tmp_path / "collector-currentness.sqlite3")
    try:
        _setup(connection)
        listing_repository = SQLiteListingRepository(connection)
        market_repository = SQLiteMarketSummaryRepository(connection)
        observer = ObserveMarketSummary(
            market_repository,
            load_hardware_catalog(ROOT / "resources/hardware_catalog.v1.json"),
            load_knowledge_base(ROOT / "resources/knowledge_base.json"),
        )
        coordinator = CollectorRunCoordinator(
            listing_repository,
            IngestOlxListing(listing_repository),
            allowed_cities=("Экибастуз",),
            market_observer=observer,
            clock=lambda: NOW,
        )
        evaluation_repository = SQLiteDealEvaluationRepository(connection)
        refresh = RefreshDealEvaluations(
            evaluation_repository,
            market_repository,
            ROOT / "resources/deal_policy.v1.json",
            ROOT / "resources/hardware_catalog.v1.json",
        )

        _collector_run(coordinator, "initial", "100 000 тг.", terminal="completed")
        assert refresh.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        # Add a valid current Hot transition and freeze its pending delivery intent.
        old_id = _append_test_evaluation(connection, "hot")
        assert evaluation_repository.reconcile_hot_notifications(NOW)
        queue = SQLiteNotificationRepository(connection)
        assert len(queue.list_pending_telegram()) == 1

        incoming_price = "100 000 тг." if same_summary else "90 000 тг."
        _collector_run(coordinator, "failed-collector", incoming_price, terminal=terminal)
        current_run = connection.execute(
            "SELECT last_run_id FROM market_summaries WHERE listing_id='target'"
        ).fetchone()[0]
        assert current_run == "failed-collector"
        assert connection.execute(
            "SELECT COUNT(*) FROM notifications WHERE notification_type='deal_hot'"
        ).fetchone()[0] == 2  # Partial collection did not create a new notification.

        ratings = SQLiteRatingFeedbackRepository(connection)
        item = next(i for i in ratings.list_candidates() if i.listing_id == "target")
        if same_summary:
            assert item.can_label and item.deal_evaluation_id == old_id
            assert evaluation_repository.page_opportunities("hot")
            assert len(queue.list_pending_telegram()) == 1
        else:
            assert not item.can_label and item.deal_evaluation_id == old_id
            with pytest.raises(ValueError, match="stale"):
                ratings.record("target", old_id, ListingLabel.HOT, LabelReason.PRICE)
            assert evaluation_repository.page_opportunities("hot") == []
            assert queue.list_pending_telegram() == []

        if same_summary:
            _collector_run(coordinator, "failed-changed", "90 000 тг.", terminal=terminal)
            item = next(i for i in ratings.list_candidates() if i.listing_id == "target")
            assert not item.can_label
            assert evaluation_repository.page_opportunities("hot") == []
            assert queue.list_pending_telegram() == []

        _collector_run(coordinator, "recovery-success", "90 000 тг.", terminal="completed")
        assert refresh.execute(
            enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1)
        )
        recovered = next(i for i in ratings.list_candidates() if i.listing_id == "target")
        assert recovered.can_label
        assert recovered.deal_evaluation_id is not None
        assert recovered.deal_evaluation_id > old_id
        assert connection.execute(
            "SELECT market_run_id FROM deal_evaluations WHERE id=?",
            (recovered.deal_evaluation_id,),
        ).fetchone() == ("recovery-success",)
    finally:
        connection.close()


def _collector_run(
    coordinator: CollectorRunCoordinator,
    run_id: str,
    price_text: str,
    *,
    terminal: str,
) -> None:
    _start(coordinator, run_id, verify_page=True)
    message = _summary(run_id, price_text, "target")
    listing = message.listing.model_copy(
        update={"title": "Dell Latitude target", "location_date_text": "Экибастуз - сегодня"}
    )
    coordinator.handle(message.model_copy(update={"listing": listing}))
    _plan(coordinator, run_id, discovered_count=1)
    if terminal == "failed":
        assert coordinator.abort_active("test_failure", "after persisted summary").state == "failed"
    elif terminal == "cancelled":
        assert coordinator.cancel_active().state == "cancelled"
    else:
        assert coordinator.complete_time_budget().state == "completed"


@pytest.mark.parametrize("terminal", ["failed", "cancelled"])
def test_failed_cross_listing_market_change_gates_consumers_and_recovers(
    tmp_path: Path, terminal: str
) -> None:
    connection = initialize_database(tmp_path / "cross-listing.sqlite3")
    try:
        _insert(connection, "target", price=40_000, detail=True)
        market = SQLiteMarketSummaryRepository(connection)
        catalog = load_hardware_catalog(ROOT / "resources/hardware_catalog.v1.json")
        policy = load_deal_policy(ROOT / "resources/deal_policy.v1.json")
        listings = SQLiteListingRepository(connection)
        coordinator = CollectorRunCoordinator(
            listings, IngestOlxListing(listings), allowed_cities=("Экибастуз",),
            market_observer=ObserveMarketSummary(
                market, catalog, load_knowledge_base(ROOT / "resources/knowledge_base.json")
            ),
            clock=lambda: NOW,
        )
        _market_collector_run(
            coordinator, "initial-pool",
            (("target", "40 000 тг."), ("comparable0", "140 000 тг."),
             ("comparable1", "142 000 тг."), ("comparable2", "144 000 тг."),
             ("comparable3", "146 000 тг.")),
            terminal="completed",
        )
        snapshot_id = connection.execute(
            "SELECT current_snapshot_id FROM advertisements WHERE listing_id='target'"
        ).fetchone()[0]
        _condition_analysis(connection, snapshot_id, "полностью исправен")
        evaluations = SQLiteDealEvaluationRepository(connection)
        refresh = RefreshDealEvaluations(
            evaluations, market, ROOT / "resources/deal_policy.v1.json",
            ROOT / "resources/hardware_catalog.v1.json",
        )
        estimate = EstimateQuickSaleForListing(market, QuickSaleMarketEstimator(policy, catalog))
        before = estimate.execute("target", as_of=NOW)
        assert before is not None and "comparable0" in before.comparable_listing_ids
        assert refresh.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        old_id, band, old_base = connection.execute(
            "SELECT id, band, quick_sale_base_minor FROM deal_evaluations "
            "WHERE listing_id='target' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert band == "hot" and old_base == before.quick_sale_base
        assert [item.listing_id for item in listings.page_current(
            filters=ListingFilters(system_band="hot")
        )] == ["target"]
        assert listings.count_current(filters=ListingFilters(system_band="hot")) == 1
        assert evaluations.current_decision("target") is not None
        assert evaluations.reconcile_hot_notifications(NOW)
        queue = SQLiteNotificationRepository(connection)
        ratings = SQLiteRatingFeedbackRepository(connection)
        assert evaluations.page_opportunities("hot")
        assert len(queue.list_pending_windows()) == len(queue.list_pending_telegram()) == 1
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        target_summary = connection.execute(
            "SELECT * FROM market_summaries WHERE listing_id='target'"
        ).fetchone()
        target_detail = connection.execute(
            "SELECT * FROM listing_snapshots WHERE id=?", (snapshot_id,)
        ).fetchone()

        # A real collector run persists B, then terminates before any evaluation refresh.
        _market_collector_run(
            coordinator, "audit-only", (("comparable0", "140 000 тг."),), terminal=terminal
        )
        assert evaluations.page_opportunities("hot")
        assert len(queue.list_pending_windows()) == len(queue.list_pending_telegram()) == 1
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        assert not refresh.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        _market_collector_run(
            coordinator, "changed-pool", (("comparable0", "150 000 тг."),), terminal=terminal
        )
        assert connection.execute(
            "SELECT asking_price_minor, last_run_id FROM market_summaries "
            "WHERE listing_id='comparable0'"
        ).fetchone() == (150_000, "changed-pool")
        assert connection.execute(
            "SELECT * FROM market_summaries WHERE listing_id='target'"
        ).fetchone() == target_summary
        assert connection.execute(
            "SELECT * FROM listing_snapshots WHERE id=?", (snapshot_id,)
        ).fetchone() == target_detail
        after = estimate.execute("target", as_of=NOW)
        assert after is not None and after.quick_sale_base != old_base
        item = next(i for i in ratings.list_candidates() if i.listing_id == "target")
        assert item.deal_evaluation_id == old_id
        # The pre-fix RED reports all four stale consumers remaining available.
        assert (
            bool(evaluations.page_opportunities("hot")),
            bool(queue.list_pending_windows()), bool(queue.list_pending_telegram()), item.can_label,
        ) == (False, False, False, False)
        assert listings.page_current(filters=ListingFilters(system_band="hot")) == []
        assert listings.count_current(filters=ListingFilters(system_band="hot")) == 0
        assert next(i for i in listings.page_current(
            filters=ListingFilters(query="target")
        ) if i.listing_id == "target").system_band is None
        assert evaluations.current_decision("target") is None
        with pytest.raises(ValueError, match="stale"):
            ratings.record("target", old_id, ListingLabel.HOT, LabelReason.PRICE)
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        sent: list[str] = []

        def send_windows(_title: str, body: str) -> bool:
            sent.append(body)
            return True

        assert WindowsNotificationDispatcher(queue, send_windows).deliver_pending().delivered == 0
        assert sent == []
        telegram_payloads: list[PendingNotification] = []

        class TestTelegramSender:
            def send_notification(
                self, _credentials: TelegramCredentials, notification: PendingNotification
            ) -> None:
                telegram_payloads.append(notification)

        telegram_dispatcher = TelegramNotificationDispatcher(
            queue, TestTelegramSender(),
            TelegramCredentials(validated_telegram_token("12345:" + "a" * 30), "123"),
        )
        assert telegram_dispatcher.deliver_pending().delivered == 0
        assert telegram_payloads == []

        _market_collector_run(
            coordinator, "successful-recovery", (("comparable0", "150 000 тг."),),
            terminal="completed",
        )
        assert refresh.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        new_id, new_base = connection.execute(
            "SELECT id, quick_sale_base_minor FROM deal_evaluations "
            "WHERE listing_id='target' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert new_id > old_id and new_base == after.quick_sale_base
        recovered = next(i for i in ratings.list_candidates() if i.listing_id == "target")
        assert recovered.can_label and recovered.deal_evaluation_id == new_id
        assert listings.page_current(
            filters=ListingFilters(system_band="hot")
        )[0].system_band == "hot"
        assert evaluations.current_decision("target") is not None
        ratings.record("target", new_id, ListingLabel.HOT, LabelReason.PRICE)
        assert evaluations.page_opportunities("hot")[0].quick_sale_base_minor == new_base
        evaluations.reconcile_hot_notifications(NOW)
        windows, telegram = queue.list_pending_windows(), queue.list_pending_telegram()
        assert windows[0].deal_evaluation_id == telegram[0].deal_evaluation_id == new_id
        assert windows[0].quick_sale_base_minor == telegram[0].quick_sale_base_minor == new_base
        assert windows[0].idempotency_key == f"deal_hot:{old_id}:windows"
        assert connection.execute(
            "SELECT COUNT(*) FROM notifications WHERE notification_type='deal_hot'"
        ).fetchone() == (2,)
        assert telegram_dispatcher.deliver_pending().delivered == 1
        assert telegram_payloads[0].quick_sale_base_minor == new_base
        assert WindowsNotificationDispatcher(queue, send_windows).deliver_pending().delivered == 1
        assert len(sent) == 1
    finally:
        connection.close()


def test_listings_share_a2_currentness_across_batches_and_owner_controls(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "listings-currentness.sqlite3")
    try:
        _setup(connection)
        seller_id = _link_seller(connection, "target")
        listings = SQLiteListingRepository(connection)
        evaluations = SQLiteDealEvaluationRepository(connection)
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        current = evaluations.current_decision("target")
        assert current is not None
        assert next(i for i in listings.page_current(
            filters=ListingFilters(system_band=current.band)
        ) if i.listing_id == "target").system_band == current.band

        # A run ID is audit provenance and an unrelated empty batch cannot stale A.
        connection.execute(
            "UPDATE market_summaries SET last_run_id='run-id-only' WHERE listing_id='target'"
        )
        connection.execute(
            """INSERT INTO deal_evaluation_batches (
                evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
                hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
            ) VALUES (?, 'test-empty', '1', 'p', '1', 'c', '{}', 'empty')""",
            (NOW.isoformat(),),
        )
        connection.commit()
        assert next(i for i in listings.page_current(
            filters=ListingFilters(system_band=current.band)
        ) if i.listing_id == "target").system_band == current.band
        assert evaluations.current_decision("target") is not None

        # An unrelated partial batch evaluates B but leaves A semantically current.
        batch_id = connection.execute(
            """INSERT INTO deal_evaluation_batches (
                evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
                hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
            ) VALUES (?, 'test-partial', '1', 'p', '1', 'c', '{}', 'partial')""",
            (NOW.isoformat(),),
        ).lastrowid
        connection.execute(
            """INSERT INTO deal_evaluations (
                batch_id, listing_id, snapshot_id, market_run_id, eligible, band,
                liquidity, liquidity_source, condition_confidence, condition_risk,
                seller_risk, hard_reject_reasons_json, reserve_reasons_json,
                unknown_reasons_json, provenance_json
            ) SELECT ?, 'comparable-0', a.current_snapshot_id, m.last_run_id, 1, 'bad',
                     'unknown', 'unknown', 'low', 'unknown', 'unknown', '[]', '[]', '[]', '{}'
              FROM advertisements AS a JOIN market_summaries AS m USING (listing_id)
              WHERE a.listing_id='comparable-0'""",
            (batch_id,),
        )
        connection.commit()
        assert next(i for i in listings.page_current(
            filters=ListingFilters(system_band=current.band)
        ) if i.listing_id == "target").system_band == current.band
        assert evaluations.current_decision("target") is not None

        # Explicit blacklist removes the verdict; whitelist restores its allowed scope.
        connection.execute(
            "UPDATE sellers SET blacklist_status=1 WHERE internal_id=?", (seller_id,)
        )
        connection.commit()
        assert listings.page_current(filters=ListingFilters(system_band=current.band)) == []
        assert evaluations.current_decision("target") is None
        connection.execute(
            "UPDATE sellers SET whitelist_status=1 WHERE internal_id=?", (seller_id,)
        )
        connection.commit()
        assert evaluations.current_decision("target") is not None
        assert listings.page_current(filters=ListingFilters(system_band=current.band))

        connection.execute(
            "UPDATE market_summaries SET source_scope='legacy_unverified' WHERE listing_id='target'"
        )
        connection.commit()
        assert listings.page_current(filters=ListingFilters(system_band=current.band)) == []
        assert evaluations.current_decision("target") is None
    finally:
        connection.close()


def _market_collector_run(
    coordinator: CollectorRunCoordinator,
    run_id: str,
    summaries: tuple[tuple[str, str], ...],
    *,
    terminal: str,
) -> None:
    _start(coordinator, run_id, verify_page=True)
    for listing_id, price_text in summaries:
        message = _summary(run_id, price_text, listing_id)
        listing = message.listing.model_copy(update={
            "title": "Dell Latitude 7420 Intel Core i5-1135G7 Intel Iris Xe 16 GB RAM 512 GB SSD",
            "location_date_text": "Экибастуз - сегодня",
        })
        coordinator.handle(message.model_copy(update={"listing": listing, "observed_at": NOW}))
    _plan(coordinator, run_id, discovered_count=len(summaries))
    if terminal == "failed":
        assert coordinator.abort_active("test_failure", "after B persisted").state == "failed"
    elif terminal == "cancelled":
        assert coordinator.cancel_active().state == "cancelled"
    else:
        assert coordinator.complete_time_budget().state == "completed"


@pytest.mark.parametrize("assignment", [
    "city_key='astana'", "asking_price_minor=150000", "currency_code='USD'",
    "cpu=NULL", "gpu=NULL", "gpu_kind='discrete'", "ram_gb=32", "ssd_gb=256",
    "brand='Lenovo'", "family='ThinkPad'", "device_class='gaming'", "exact_model_key=NULL",
    "evidence_quality='ambiguous'", "source_scope='legacy_unverified'",
    "bounded_newest_first=1", "search_minimum_price_minor=50000",
    "search_maximum_price_minor=250000", "search_bounds_known=0",
])
def test_comparable_semantic_fields_invalidate_dependent_evaluation(
    tmp_path: Path, assignment: str
) -> None:
    connection = initialize_database(tmp_path / "market-fields.sqlite3")
    try:
        _setup(connection)
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        evaluations = SQLiteDealEvaluationRepository(connection)
        ratings = SQLiteRatingFeedbackRepository(connection)
        assert evaluations.page_opportunities("potential")
        target = connection.execute(
            "SELECT * FROM market_summaries WHERE listing_id='target'"
        ).fetchone()
        connection.execute(
            f"UPDATE market_summaries SET {assignment} WHERE listing_id='comparable-0'"
        )
        connection.commit()
        assert connection.execute(
            "SELECT * FROM market_summaries WHERE listing_id='target'"
        ).fetchone() == target
        assert not next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        assert evaluations.page_opportunities("potential") == []
    finally:
        connection.close()


def test_new_observation_time_is_semantic_market_recency_not_a_run_id(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market-recency.sqlite3")
    try:
        _setup(connection)
        refresh = _service(connection)
        assert refresh.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        market = SQLiteMarketSummaryRepository(connection)
        candidate = market.candidate("target")
        assert candidate is not None
        estimator = QuickSaleMarketEstimator(
            load_deal_policy(ROOT / "resources/deal_policy.v1.json"),
            load_hardware_catalog(ROOT / "resources/hardware_catalog.v1.json"),
        )
        later = NOW + timedelta(days=1)
        assert estimator.estimate(candidate, market.comparables_in_city("ekibastuz"), as_of=later)
        connection.execute(
            "UPDATE market_summaries SET last_seen_at=?, last_run_id='later-observation' "
            "WHERE listing_id='comparable-0'", (later.isoformat(),)
        )
        connection.commit()
        # Unequal recency weights reduce this exactly-four-sample pool below Kish support.
        assert estimator.estimate(
            candidate, market.comparables_in_city("ekibastuz"), as_of=later
        ) is None
        ratings = SQLiteRatingFeedbackRepository(connection)
        assert not next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        assert refresh.execute(enabled_cities=("Экибастуз",), as_of=later)
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
    finally:
        connection.close()


def test_market_membership_owner_controls_and_restart_currentness(tmp_path: Path) -> None:
    database = tmp_path / "market-restart.sqlite3"
    connection = initialize_database(database)
    try:
        _setup(connection)
        seller_id = _link_seller(connection, "comparable-0")
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        ratings = SQLiteRatingFeedbackRepository(connection)
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        # Automatic commercial history remains neutral for private evidence.
        connection.execute(
            "UPDATE sellers SET seller_type='commercial', commercial_score=100 "
            "WHERE internal_id=?", (seller_id,)
        )
        connection.commit()
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        _insert(connection, "other-city", price=120000, city="astana")
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        connection.execute(
            "UPDATE sellers SET blacklist_status=1 WHERE internal_id=?", (seller_id,)
        )
        connection.commit()
        assert not next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
    finally:
        connection.close()
    connection = initialize_database(database)
    try:
        ratings = SQLiteRatingFeedbackRepository(connection)
        assert not next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        connection.execute(
            "UPDATE sellers SET whitelist_status=1 WHERE internal_id=?", (seller_id,)
        )
        connection.commit()
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        _insert(connection, "new-comparable", price=140000)
        assert not next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        connection.execute("DELETE FROM market_summaries WHERE listing_id='new-comparable'")
        connection.commit()
        assert not next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
    finally:
        connection.close()


def test_old_evaluation_without_market_binding_fails_safe_without_rewriting_history(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "old-market-evidence.sqlite3")
    try:
        _setup(connection)
        refresh = _service(connection)
        assert refresh.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        payload = json.loads(connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE listing_id='target'"
        ).fetchone()[0])
        del payload["evaluation_evidence"]["candidate"]["market_dependency_sha256"]
        old_id = _append_test_evaluation(connection, "potential", provenance=json.dumps(payload))
        historical = connection.execute(
            "SELECT * FROM deal_evaluations WHERE id=?", (old_id,)
        ).fetchone()
        ratings = SQLiteRatingFeedbackRepository(connection)
        assert not next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        assert refresh.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert connection.execute(
            "SELECT * FROM deal_evaluations WHERE id=?", (old_id,)
        ).fetchone() == historical
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
    finally:
        connection.close()


def test_market_fingerprint_is_once_per_city_per_read_and_not_cached_across_transactions(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "market-read-snapshot.sqlite3")
    try:
        _setup(connection)
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        ratings = SQLiteRatingFeedbackRepository(connection)
        original = SQLiteMarketSummaryRepository.comparables_in_city
        with patch.object(
            SQLiteMarketSummaryRepository, "comparables_in_city", autospec=True,
            side_effect=original,
        ) as read_pool:
            items = ratings.list_candidates()
            assert len(items) == 5 and read_pool.call_count == 1
            assert next(i for i in items if i.listing_id == "target").can_label
        connection.execute(
            "UPDATE market_summaries SET asking_price_minor=150000 WHERE listing_id='comparable-0'"
        )
        assert not next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        connection.rollback()
        assert next(i for i in ratings.list_candidates() if i.listing_id == "target").can_label
        with patch.object(
            SQLiteMarketSummaryRepository, "comparables_in_city", autospec=True,
            side_effect=original,
        ) as read_pool:
            ratings.list_candidates()
            assert read_pool.call_count == 1
    finally:
        connection.close()
