"""Stage 4A evidence, versioning, scope, and read-only opportunity regression tests."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from ai_laptop_hunter.application.analysis_persistence import ANALYZER_VERSION
from ai_laptop_hunter.application.deal_evaluation_refresh import RefreshDealEvaluations
from ai_laptop_hunter.application.deal_evaluation_runtime import DealEvaluationRuntime
from ai_laptop_hunter.domain.condition_evidence import ConditionEvidenceExtractor
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.market_evidence import MarketHardware, SummaryMarketObservation
from ai_laptop_hunter.domain.quick_sale import QuickSaleMarketEstimator
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog

NOW = datetime(2026, 9, 29, 12, tzinfo=UTC)
ROOT = Path(__file__).parents[1]
HARDWARE = MarketHardware(
    cpu="Intel Core i5-1135G7",
    gpu="Intel Iris Xe Graphics",
    gpu_kind="integrated",
    ram_gb=16,
    ssd_gb=512,
    brand="Dell",
    family="Latitude",
    device_class="business",
    exact_model_key="latitude-7420",
)


def _insert(
    connection: sqlite3.Connection,
    listing_id: str,
    *,
    price: int,
    city: str = "экибастуз",
    detail: bool = False,
    eligibility: str = "eligible",
    run_id: str = "run-one",
) -> None:
    connection.execute(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, description, current_price_minor,
            currency_code, first_seen_at, last_seen_at, status, rating,
            integrated_gpu, discrete_gpu, eligibility_status
        ) VALUES (?, ?, ?, ?, ?, 'KZT', ?, ?, 'active', 99, ?, ?, ?)
        """,
        (
            listing_id,
            f"https://www.olx.kz/d/{listing_id}",
            f"Dell Latitude {listing_id}",
            "экран разбит, не включается",
            price + 40_000,
            NOW.isoformat(),
            NOW.isoformat(),
            "Intel UHD Graphics 620",
            "stale GPU",
            eligibility,
        ),
    )
    if detail:
        connection.execute(
            """
            INSERT INTO listing_snapshots (
                listing_id, observed_at, content_hash, title, description, photo_urls_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                listing_id,
                NOW.isoformat(),
                listing_id,
                f"Dell Latitude {listing_id}",
                "экран разбит, не включается",
                '["https://private/photo.jpg"]',
            ),
        )
    connection.commit()
    SQLiteMarketSummaryRepository(connection).upsert(
        SummaryMarketObservation(
            listing_id=listing_id,
            city_key=city,
            asking_price_minor=price,
            currency_code="KZT",
            observed_at=NOW,
            title_sha256="title-hash",
            hardware=HARDWARE,
            evidence_quality="exact_summary",
            parser_version="parser-1",
            catalog_version="catalog-1",
            knowledge_version="knowledge-1",
            run_id=run_id,
            search_minimum_price_minor=None,
            search_maximum_price_minor=None,
            search_bounds_known=True,
            bounded_newest_first=False,
        )
    )


def _setup(connection: sqlite3.Connection) -> None:
    _insert(connection, "target", price=100_000, detail=True)
    for index, price in enumerate((140_000, 142_000, 144_000, 146_000)):
        _insert(connection, f"comparable-{index}", price=price)


def _service(
    connection: sqlite3.Connection,
    policy: Path | None = None,
    catalog: Path | None = None,
) -> RefreshDealEvaluations:
    return RefreshDealEvaluations(
        SQLiteDealEvaluationRepository(connection),
        SQLiteMarketSummaryRepository(connection),
        policy or ROOT / "resources" / "deal_policy.v1.json",
        catalog or ROOT / "resources" / "hardware_catalog.v1.json",
    )


def _batch_count(connection: sqlite3.Connection) -> int:
    return int(connection.execute("SELECT COUNT(*) FROM deal_evaluation_batches").fetchone()[0])


def _condition_analysis(connection: sqlite3.Connection, snapshot_id: int, text: str) -> None:
    listing_id = connection.execute(
        "SELECT listing_id FROM listing_snapshots WHERE id = ?", (snapshot_id,)
    ).fetchone()[0]
    evidence = ConditionEvidenceExtractor().extract(title=text, description=None, ocr_text=None)
    connection.execute(
        """INSERT INTO analysis_runs (
             listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
             confidence, rating, explanation_json, extracted_attributes_json
           ) VALUES (?, ?, ?, 'unrated', ?, NULL, NULL, '{}', ?)""",
        (
            listing_id,
            snapshot_id,
            ANALYZER_VERSION,
            NOW.isoformat(),
            json.dumps({"condition_evidence": evidence.to_json_value()}, ensure_ascii=False),
        ),
    )
    connection.commit()


def test_condition_evidence_uses_only_current_snapshot_and_keeps_raw_text_out(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "stage4b-condition.sqlite3")
    try:
        _setup(connection)
        snapshot_id = connection.execute(
            "SELECT MAX(id) FROM listing_snapshots WHERE listing_id = 'target'"
        ).fetchone()[0]
        _condition_analysis(connection, snapshot_id, "полностью исправен")
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        first = connection.execute(
            """SELECT condition_confidence, provenance_json FROM deal_evaluations
               WHERE listing_id = 'target' ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        assert first[0] == "medium"
        assert json.loads(first[1])["condition_source"] == "explicit_clean_seller_claim"
        assert "полностью исправен" not in first[1]
        connection.execute(
            """INSERT INTO listing_snapshots (
                 listing_id, observed_at, content_hash, title, description, photo_urls_json
               ) VALUES ('target', ?, 'new-snapshot', 'Target', 'экран разбит', '[]')""",
            (NOW.isoformat(),),
        )
        connection.commit()
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1))
        second = connection.execute(
            """SELECT condition_confidence, provenance_json FROM deal_evaluations
               WHERE listing_id = 'target' ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        assert second[0] == "low"
        assert json.loads(second[1])["condition_source"] == "pending/unparsed"
    finally:
        connection.close()


def _link_seller(connection: sqlite3.Connection, listing_id: str) -> int:
    seller_id = connection.execute(
        """INSERT INTO sellers (
               platform, identity_key, display_name, first_seen_at, last_seen_at,
               created_at, updated_at
           ) VALUES ('olx.kz', 'test-seller', 'Test seller', ?, ?, ?, ?)""",
        (NOW.isoformat(),) * 4,
    ).lastrowid
    assert seller_id is not None
    connection.execute(
        "UPDATE advertisements SET seller_id = ? WHERE listing_id = ?",
        (seller_id, listing_id),
    )
    connection.commit()
    return seller_id


def test_evidence_versioning_is_append_only_and_legacy_rating_is_untouched(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "stage4a.sqlite3")
    try:
        _setup(connection)
        _insert(connection, "filtered", price=50_000, detail=True, eligibility="filtered_blacklist")
        _insert(connection, "outside", price=40_000, city="астана", detail=True)
        current_inputs = SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",))
        target_input = next(item for item in current_inputs if item.listing_id == "target")
        assert target_input.hardware.gpu == "Intel Iris Xe Graphics"
        assert target_input.asking_price_minor == 100_000
        connection.execute(
            """INSERT INTO listing_label_events (listing_id, label, reason_code, labelled_at)
               VALUES ('target', 'bad', 'condition', '2026-09-01')"""
        )
        connection.commit()
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert not service.execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1))
        assert _batch_count(connection) == 1
        rows = connection.execute(
            """SELECT listing_id, eligible, band, asking_price_minor, condition_confidence,
                      seller_risk, provenance_json, quick_sale_base_minor,
                      stronger_candidate_count FROM deal_evaluations ORDER BY listing_id"""
        ).fetchall()
        assert [row[0] for row in rows] == ["filtered", "target"]
        assert rows[0][1:3] == (0, None)
        assert rows[1][1:4] == (1, "potential", 100_000)
        assert rows[1][4:6] == ("low", "unknown")
        assert json.loads(rows[1][6])["condition_source"] == "pending/unparsed"
        assert connection.execute(
            "SELECT hard_reject_reasons_json FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone() == ("[]",)
        assert rows[1][7] is not None
        assert rows[1][8] == 0  # Outside-city and filtered records never add scarcity.
        assert connection.execute(
            "SELECT evidence_confidence, is_gaming FROM deal_evaluations "
            "WHERE listing_id = 'target'"
        ).fetchone() == ("high", 0)
        assert SQLiteDealEvaluationRepository(connection).count_opportunities("potential") == 1
        assert connection.execute(
            "SELECT label FROM listing_label_events WHERE listing_id = 'target'"
        ).fetchone() == ("bad",)
        assert connection.execute(
            "SELECT rating FROM advertisements WHERE listing_id = 'target'"
        ).fetchone() == (99,)
        assert connection.execute(
            "SELECT analysis_confidence FROM advertisements WHERE listing_id = 'target'"
        ).fetchone() == (None,)
        text = " ".join(
            str(value)
            for row in connection.execute("SELECT * FROM deal_evaluations")
            for value in row
            if value is not None
        )
        assert "экран разбит" not in text
        assert "private/photo" not in text
        assert "stale GPU" not in text
        first_band = rows[1][2]
        connection.execute(
            "UPDATE market_summaries SET asking_price_minor = 95_000 WHERE listing_id = 'target'"
        )
        connection.commit()
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=2))
        assert _batch_count(connection) == 2
        assert connection.execute(
            "SELECT asking_price_minor, band FROM deal_evaluations "
            "WHERE batch_id = 1 AND listing_id = 'target'"
        ).fetchone() == (100_000, first_band)
        assert connection.execute(
            "SELECT asking_price_minor FROM deal_evaluations "
            "WHERE batch_id = 2 AND listing_id = 'target'"
        ).fetchone() == (95_000,)
        policy_copy = tmp_path / "deal_policy.v1.json"
        policy_copy.write_bytes((ROOT / "resources" / "deal_policy.v1.json").read_bytes() + b"\n")
        changed_policy = _service(connection, policy_copy)
        assert changed_policy.execute(
            enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=3)
        )
        catalog_copy = tmp_path / "hardware_catalog.v1.json"
        catalog_copy.write_bytes(
            (ROOT / "resources" / "hardware_catalog.v1.json").read_bytes() + b"\n"
        )
        changed_catalog = _service(connection, policy_copy, catalog_copy)
        assert changed_catalog.execute(
            enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=4)
        )
        versions = connection.execute(
            """SELECT policy_schema_version, policy_sha256,
                      hardware_catalog_schema_version, hardware_catalog_sha256
               FROM deal_evaluation_batches ORDER BY id"""
        ).fetchall()
        assert versions[0][0] == versions[2][0] == "1"
        assert versions[0][1] != versions[2][1]
        assert versions[2][2] == versions[3][2] == "1"
        assert versions[2][3] != versions[3][3]
        _insert(connection, "new-alternative", price=110_000, detail=True)
        assert changed_catalog.execute(
            enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=5)
        )
        assert _batch_count(connection) == 5
        assert changed_catalog.execute(
            enabled_cities=("Экибастуз", "Астана"), as_of=NOW + timedelta(minutes=6)
        )
        assert _batch_count(connection) == 6
        connection.execute(
            "UPDATE advertisements SET eligibility_status = 'filtered_commercial' "
            "WHERE listing_id = 'target'"
        )
        connection.commit()
        assert changed_catalog.execute(
            enabled_cities=("Экибастуз", "Астана"), as_of=NOW + timedelta(minutes=7)
        )
        assert connection.execute(
            "SELECT eligible, band FROM deal_evaluations "
            "WHERE batch_id = 7 AND listing_id = 'target'"
        ).fetchone() == (0, None)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE deal_evaluations SET band = 'hot' WHERE id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM deal_evaluation_batches WHERE id = 1")
        assert connection.execute(
            "SELECT label FROM listing_label_events WHERE listing_id = 'target'"
        ).fetchone() == ("bad",)
        assert connection.execute("SELECT COUNT(*) FROM notifications").fetchone() == (0,)
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        connection.close()


def test_market_pool_is_loaded_once_per_enabled_city(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market.sqlite3")
    try:
        _setup(connection)
        _insert(connection, "target-two", price=90_000, detail=True)
        _insert(connection, "another-city", price=80_000, city="астана", detail=True)
        market = SQLiteMarketSummaryRepository(connection)
        service = RefreshDealEvaluations(
            SQLiteDealEvaluationRepository(connection),
            market,
            ROOT / "resources" / "deal_policy.v1.json",
            ROOT / "resources" / "hardware_catalog.v1.json",
        )
        with patch.object(market, "comparables_in_city", wraps=market.comparables_in_city) as scan:
            service.execute(enabled_cities=("Экибастуз", "Астана"), as_of=NOW)
        assert sorted(call.args[0] for call in scan.call_args_list) == ["астана", "экибастуз"]
        assert connection.execute(
            "SELECT COUNT(*) FROM deal_evaluations WHERE listing_id = 'another-city'"
        ).fetchone() == (1,)
        assert service.execute(enabled_cities=(), as_of=NOW)
        assert connection.execute(
            "SELECT COUNT(*) FROM deal_evaluations WHERE batch_id = 2"
        ).fetchone() == (3,)
        scope = json.loads(
            connection.execute(
                "SELECT scope_json FROM deal_evaluation_batches WHERE id = 2"
            ).fetchone()[0]
        )
        assert scope == {"mode": "all_known_cities", "cities": []}
    finally:
        connection.close()


def test_relevant_market_change_versions_but_other_city_does_not(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market-changed.sqlite3")
    try:
        _setup(connection)
        _insert(connection, "astana-only", price=20_000, city="астана")
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        first = connection.execute(
            "SELECT quick_sale_low_minor, quick_sale_base_minor FROM deal_evaluations"
        ).fetchone()
        connection.execute(
            "UPDATE market_summaries SET asking_price_minor = 25_000 "
            "WHERE listing_id = 'astana-only'"
        )
        connection.commit()
        assert not service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        connection.execute(
            "UPDATE market_summaries SET asking_price_minor = 160_000 "
            "WHERE listing_id = 'comparable-0'"
        )
        connection.commit()
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        second = connection.execute(
            "SELECT quick_sale_low_minor, quick_sale_base_minor "
            "FROM deal_evaluations WHERE batch_id = 2"
        ).fetchone()
        assert first != second
    finally:
        connection.close()


def test_evaluator_version_change_creates_a_new_batch(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "version.sqlite3")
    try:
        _setup(connection)
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        with patch(
            "ai_laptop_hunter.application.deal_evaluation_refresh.EVALUATOR_VERSION",
            "stage4b.1.0.1",
        ):
            assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert connection.execute(
            "SELECT evaluator_version FROM deal_evaluation_batches ORDER BY id"
        ).fetchall() == [("stage4b.1.0.0",), ("stage4b.1.0.1",)]
    finally:
        connection.close()


def test_no_cross_city_estimate_when_only_other_city_has_comparables(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "no-cross-city.sqlite3")
    try:
        _insert(connection, "target", price=100_000, detail=True)
        for index in range(4):
            _insert(connection, f"astana-{index}", price=140_000, city="астана")
        _service(connection).execute(enabled_cities=("Экибастуз", "Астана"), as_of=NOW)
        assert connection.execute(
            "SELECT quick_sale_base_minor FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone() == (None,)
    finally:
        connection.close()


def test_band_queries_and_ui_refresh_are_read_only(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QPlainTextEdit, QTableView

    from ai_laptop_hunter.presentation.opportunities_panel import OpportunitiesPanel

    app = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "ui.sqlite3")
    try:
        _setup(connection)
        _insert(connection, "target-two", price=90_000, detail=True)
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        repository = SQLiteDealEvaluationRepository(connection)
        assert repository.count_opportunities("hot") == 0  # Legacy rating is 99.
        assert repository.count_opportunities("potential") == 2
        assert [item.listing_id for item in repository.page_opportunities("potential")] == [
            "target-two",
            "target",
        ]
        before = _batch_count(connection)
        panel = OpportunitiesPanel(repository, band="potential", empty_message="Пусто")
        panel.refresh()
        table = panel.findChild(QTableView)
        assert table is not None
        table.selectRow(0)
        app.processEvents()
        detail = panel.findChild(QPlainTextEdit)
        assert detail is not None
        assert table.model().headerData(1, Qt.Orientation.Horizontal) == "Цена объявления"
        assert "Цена продавца:" in detail.toPlainText()
        assert "Подготовка:" in detail.toPlainText()
        assert "Маржа" in detail.toPlainText()
        assert "Неизвестно:" in detail.toPlainText()
        assert "Состояние не проверено структурно" in detail.toPlainText()
        assert _batch_count(connection) == before
        connection.execute(
            """INSERT INTO advertisements (
                   listing_id, source_url, title, first_seen_at, last_seen_at, status,
                   eligibility_status
               ) VALUES ('actual-hot', 'https://www.olx.kz/d/actual-hot', 'Actual Hot',
                         '2026-09-29', '2026-09-29', 'active', 'eligible')"""
        )
        connection.execute(
            """INSERT INTO deal_evaluations (
                   batch_id, listing_id, eligible, band, liquidity, liquidity_source,
                   condition_confidence, condition_risk, seller_risk,
                   hard_reject_reasons_json, reserve_reasons_json,
                   unknown_reasons_json, provenance_json
               ) VALUES (1, 'actual-hot', 1, 'hot', 'fast', 'family_prior',
                         'high', 'low', 'low', '[]', '[]', '[]',
                         '{"condition_source":"structured"}')"""
        )
        connection.commit()
        assert repository.count_opportunities("hot") == 1  # No numeric rating on this row.
        connection.execute(
            "UPDATE advertisements SET status = 'removed' WHERE listing_id = 'actual-hot'"
        )
        connection.commit()
        assert repository.count_opportunities("hot") == 0
        panel.close()
    finally:
        connection.close()


def test_runtime_evaluates_existing_rows_then_accepts_refresh_request(tmp_path: Path) -> None:
    database_path = tmp_path / "startup.sqlite3"
    connection = initialize_database(database_path)
    _setup(connection)
    runtime = DealEvaluationRuntime(
        database_path,
        ROOT / "resources" / "deal_policy.v1.json",
        ROOT / "resources" / "hardware_catalog.v1.json",
        ("Экибастуз",),
    )
    try:
        runtime.start()
        _wait_for_batches(connection, 1)
        connection.execute(
            "UPDATE market_summaries SET asking_price_minor = 90_000 WHERE listing_id = 'target'"
        )
        connection.commit()
        runtime.request_run()
        _wait_for_batches(connection, 2)
    finally:
        runtime.stop()
        connection.close()


def test_blacklisting_seller_refreshes_other_candidates_market_evidence(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation.seller_window import SellerPanel

    app = QApplication.instance() or QApplication([])
    database_path = tmp_path / "seller-comparable.sqlite3"
    connection = initialize_database(database_path)
    _setup(connection)
    _insert(connection, "comparable-4", price=148_000)
    seller_id = _link_seller(connection, "comparable-0")
    market = SQLiteMarketSummaryRepository(connection)
    target = SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",))[0]
    assert target.listing_id == "target"
    estimator = QuickSaleMarketEstimator(
        load_deal_policy(ROOT / "resources" / "deal_policy.v1.json"),
        load_hardware_catalog(ROOT / "resources" / "hardware_catalog.v1.json"),
    )
    first_estimate = estimator.estimate(
        target.market_candidate, market.comparables_in_city(target.city_key), as_of=NOW
    )
    assert first_estimate is not None
    assert "comparable-0" in first_estimate.comparable_listing_ids
    runtime = DealEvaluationRuntime(
        database_path,
        ROOT / "resources" / "deal_policy.v1.json",
        ROOT / "resources" / "hardware_catalog.v1.json",
        ("Экибастуз",),
    )
    panel: SellerPanel | None = None
    try:
        runtime.start()
        _wait_for_batches(connection, 1)
        previous_batch = _batch_count(connection)
        panel = SellerPanel(
            SQLiteSellerRepository(connection), on_eligibility_changed=runtime.request_run
        )
        panel._table.selectRow(0)
        with patch(
            "ai_laptop_hunter.presentation.seller_window._reason_dialog", return_value="manual"
        ):
            panel._ignore.click()
        app.processEvents()
        _wait_for_batches(connection, previous_batch + 1)
        assert connection.execute(
            "SELECT eligibility_status FROM advertisements WHERE listing_id = 'comparable-0'"
        ).fetchone() == ("filtered_blacklist",)
        assert connection.execute(
            "SELECT blacklist_status FROM sellers WHERE internal_id = ?", (seller_id,)
        ).fetchone() == (1,)
        second_estimate = estimator.estimate(
            target.market_candidate, market.comparables_in_city(target.city_key), as_of=NOW
        )
        assert second_estimate is not None
        assert "comparable-0" not in second_estimate.comparable_listing_ids
        assert connection.execute(
            "SELECT quick_sale_base_minor FROM deal_evaluations "
            "WHERE batch_id = ? AND listing_id = 'target'",
            (previous_batch + 1,),
        ).fetchone() == (second_estimate.quick_sale_base,)
        assert connection.execute(
            "SELECT quick_sale_base_minor FROM deal_evaluations "
            "WHERE batch_id = ? AND listing_id = 'target'",
            (previous_batch,),
        ).fetchone() == (first_estimate.quick_sale_base,)
    finally:
        if panel is not None:
            panel.close()
        runtime.stop()
        connection.close()


def test_seller_panel_requests_refresh_only_after_successful_manual_mutation(
    tmp_path: Path,
) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation.seller_window import SellerPanel

    app = QApplication.instance() or QApplication([])
    database_path = tmp_path / "seller-actions.sqlite3"
    connection = initialize_database(database_path)
    reader = sqlite3.connect(database_path)
    panel: SellerPanel | None = None
    try:
        _insert(connection, "seller-listing", price=100_000)
        seller_id = _link_seller(connection, "seller-listing")
        callbacks: list[tuple[int, int, str]] = []

        def record_committed_status() -> None:
            row = reader.execute(
                """SELECT s.blacklist_status, s.whitelist_status, a.eligibility_status
                   FROM sellers AS s JOIN advertisements AS a ON a.seller_id = s.internal_id
                   WHERE s.internal_id = ?""",
                (seller_id,),
            ).fetchone()
            assert row is not None
            callbacks.append(row)

        panel = SellerPanel(
            SQLiteSellerRepository(connection), on_eligibility_changed=record_committed_status
        )
        panel.refresh()
        app.processEvents()
        assert callbacks == []
        actions = (
            (panel._ignore, (1, 0, "filtered_blacklist")),
            (panel._unblock, (0, 0, "eligible")),
            (panel._whitelist, (0, 1, "eligible")),
            (panel._remove_whitelist, (0, 0, "eligible")),
        )
        for button, expected in actions:
            panel._table.selectRow(0)
            with patch(
                "ai_laptop_hunter.presentation.seller_window._reason_dialog", return_value="manual"
            ):
                button.click()
            app.processEvents()
            assert callbacks[-1] == expected
        assert len(callbacks) == 4
        panel.refresh()
        assert len(callbacks) == 4
        connection.execute(
            """CREATE TRIGGER reject_manual_blacklist BEFORE UPDATE OF eligibility_status
               ON advertisements WHEN NEW.eligibility_status = 'filtered_blacklist'
               BEGIN SELECT RAISE(ABORT, 'test rollback'); END"""
        )
        connection.commit()
        panel._table.selectRow(0)
        with (
            patch(
                "ai_laptop_hunter.presentation.seller_window._reason_dialog",
                return_value="manual",
            ),
            pytest.raises(PersistenceError),
        ):
            panel._blacklist_selected()
        assert len(callbacks) == 4
        assert reader.execute(
            "SELECT blacklist_status FROM sellers WHERE internal_id = ?", (seller_id,)
        ).fetchone() == (0,)
    finally:
        if panel is not None:
            panel.close()
        reader.close()
        connection.close()


def _wait_for_batches(connection: sqlite3.Connection, expected: int) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if _batch_count(connection) >= expected:
            return
        time.sleep(0.05)
    raise AssertionError(f"Expected {expected} evaluation batches")


def test_invalid_listing_does_not_erase_valid_batch(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "invalid.sqlite3")
    try:
        _setup(connection)
        _insert(connection, "invalid", price=80_000, detail=True)
        connection.execute(
            "UPDATE market_summaries SET device_class = 'gaming' WHERE listing_id = 'invalid'"
        )
        connection.commit()
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert connection.execute("SELECT listing_id FROM deal_evaluations").fetchall() == [
            ("target",)
        ]
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        connection.close()
