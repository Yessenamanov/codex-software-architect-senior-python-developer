"""Stage 4A evidence, versioning, scope, and read-only opportunity regression tests."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from ai_laptop_hunter.application.analysis_persistence import ANALYZER_VERSION
from ai_laptop_hunter.application.deal_evaluation_refresh import (
    EVALUATOR_VERSION,
    RefreshDealEvaluations,
    _current_condition,
    _current_seller_risk,
)
from ai_laptop_hunter.application.deal_evaluation_runtime import DealEvaluationRuntime
from ai_laptop_hunter.domain.condition_evidence import ConditionEvidenceExtractor
from ai_laptop_hunter.domain.deal_evaluation import DealCandidate, evaluate_deal_batch
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.market_evidence import (
    MarketHardware,
    SourceScope,
    SummaryMarketObservation,
)
from ai_laptop_hunter.domain.quick_sale import QuickSaleMarketEstimator
from ai_laptop_hunter.domain.sellers import SellerEligibility
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    EvaluationVersion,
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
    city: str = "ekibastuz",
    detail: bool = False,
    eligibility: str = "eligible",
    run_id: str = "run-one",
    source_scope: SourceScope = "private_verified",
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
        snapshot_id = connection.execute(
            """
            INSERT INTO listing_snapshots (
                listing_id, observed_at, content_hash, title, description,
                price_minor, currency_code, photo_urls_json
            ) VALUES (?, ?, ?, ?, ?, ?, 'KZT', ?)
            """,
            (
                listing_id,
                NOW.isoformat(),
                listing_id,
                f"Dell Latitude {listing_id}",
                "экран разбит, не включается",
                price + 40_000,
                '["https://private/photo.jpg"]',
            ),
        ).lastrowid
        connection.execute(
            "UPDATE advertisements SET current_snapshot_id = ? WHERE listing_id = ?",
            (snapshot_id, listing_id),
        )
    connection.commit()
    if "source_scope" not in {
        row[1] for row in connection.execute("PRAGMA table_info(market_summaries)")
    }:
        connection.execute(
            """INSERT INTO market_summaries (
                 listing_id, city_key, asking_price_minor, currency_code, first_seen_at,
                 last_seen_at, title_sha256, evidence_quality, parser_version,
                 catalog_version, knowledge_version, last_run_id, search_bounds_known,
                 bounded_newest_first
               ) VALUES (?, ?, ?, 'KZT', ?, ?, 'legacy-title', 'ambiguous', 'parser-1',
                         'catalog-1', 'knowledge-1', ?, 1, 0)""",
            (listing_id, city, price, NOW.isoformat(), NOW.isoformat(), run_id),
        )
        connection.commit()
        return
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
            source_scope=source_scope,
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
        snapshot_id = connection.execute(
            """INSERT INTO listing_snapshots (
                 listing_id, observed_at, content_hash, title, description, photo_urls_json
               ) VALUES ('target', ?, 'new-snapshot', 'Target', 'экран разбит', '[]')""",
            (NOW.isoformat(),),
        ).lastrowid
        connection.execute(
            "UPDATE advertisements SET current_snapshot_id = ? WHERE listing_id = 'target'",
            (snapshot_id,),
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


def test_training_evidence_v2_freezes_complete_inputs_and_owner_policy(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "training-evidence-v2.sqlite3")
    try:
        _setup(connection)
        snapshot_id = int(connection.execute(
            "SELECT current_snapshot_id FROM advertisements WHERE listing_id = 'target'"
        ).fetchone()[0])
        connection.execute(
            "UPDATE listing_snapshots SET title = 'Apple MacBook Pro target' WHERE id = ?",
            (snapshot_id,),
        )
        connection.execute(
            """UPDATE advertisements SET title = 'Apple MacBook Pro target',
                      manufacturer = 'Apple', model = 'MacBook Pro',
                      cpu = 'Intel Core i5-1135G7',
                      integrated_gpu = 'Intel Iris Xe Graphics' WHERE listing_id = 'target'"""
        )
        connection.execute(
            """UPDATE market_summaries SET brand = 'Apple', family = 'Latitude',
                      device_class = 'business', exact_model_key = 'apple-macbook-pro'
               WHERE listing_id = 'target'"""
        )
        connection.execute(
            "UPDATE market_summaries SET brand = 'Apple', family = 'Latitude', "
            "device_class = 'business' "
            "WHERE listing_id <> 'target'"
        )
        connection.commit()
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        row = connection.execute(
            """SELECT e.band, e.provenance_json, b.hardware_catalog_schema_version,
                      b.hardware_catalog_sha256, b.policy_schema_version, b.policy_sha256
               FROM deal_evaluations AS e JOIN deal_evaluation_batches AS b ON b.id=e.batch_id
               WHERE e.listing_id='target' ORDER BY e.id DESC LIMIT 1"""
        ).fetchone()
        assert row is not None
        assert row[0] == "bad"
        provenance = json.loads(row[1])
        evidence = provenance["training_evidence_v2"]
        assert evidence["schema_version"] == "2"
        assert evidence["identity"] == {
            "listing_id": "target",
            "snapshot_id": snapshot_id,
            "source_scope": "private_verified",
            "city_key": "ekibastuz",
            "currency_code": "KZT",
            "asking_price_minor": 100_000,
            "title_sha256": "title-hash",
            "parser_version": "parser-1",
            "source_evidence_quality": "exact_summary",
        }
        hardware = evidence["hardware"]
        assert hardware["cpu_raw"] is None
        assert hardware["cpu_normalized"] == "Intel Core i5-1135G7"
        assert hardware["cpu_catalog"]["vendor"] == "intel"
        assert hardware["gpu_raw"]["integrated"] is None
        assert hardware["gpu_normalized"] == "Intel Iris Xe Graphics"
        assert hardware["displayed_model"] is None
        assert hardware["ram_gb"] == 16 and hardware["ssd_gb"] == 512
        assert evidence["economics"]["asking_price_minor"] == 100_000
        assert evidence["economics"]["quick_sale_base_minor"] is not None
        assert evidence["economics"]["margin_base_minor"] is not None
        market = evidence["evaluation_evidence"]["market_estimate"]
        assert market["physical_comparable_count"] > 0
        assert market["effective_sample_size"] > 0
        assert market["q50"] is not None and market["q80"] is not None
        assert hardware["year_or_generation"] is None
        assert evidence["owner_policy"] == provenance["owner_policy"]
        assert evidence["owner_policy"]["version"] == "1"
        assert evidence["owner_policy"]["result"] == "rejected"
        assert evidence["owner_policy"]["reason"] == "Правило владельца: Mac до M1 неинтересен"
        assert connection.execute(
            "SELECT hard_reject_reasons_json FROM deal_evaluations WHERE listing_id='target'"
        ).fetchone() == ('["owner_pre_m1_mac"]',)
        assert evidence["versions"]["hardware_catalog_schema_version"] == row[2]
        assert evidence["versions"]["hardware_catalog_sha256"] == row[3]
        assert evidence["versions"]["policy_schema_version"] == row[4]
        assert evidence["versions"]["policy_sha256"] == row[5]
        assert provenance["evaluation_evidence"]["schema_version"] == "1"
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
        _insert(connection, "outside", price=40_000, city="astana", detail=True)
        current_inputs = SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",))
        target_input = next(item for item in current_inputs if item.listing_id == "target")
        assert target_input.hardware.gpu == "Intel Iris Xe Graphics"
        assert target_input.asking_price_minor == 100_000
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        connection.execute(
            """INSERT INTO listing_label_events (
                   listing_id, deal_evaluation_id, label, reason_code, labelled_at
               ) SELECT listing_id, id, 'bad', 'condition', '2026-09-01'
                 FROM deal_evaluations WHERE listing_id = 'target'"""
        )
        connection.commit()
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
        assert rows[1][4:6] == ("low", "low")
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
            "UPDATE advertisements SET eligibility_status = 'filtered_blacklist' "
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
        _insert(connection, "another-city", price=80_000, city="astana", detail=True)
        market = SQLiteMarketSummaryRepository(connection)
        service = RefreshDealEvaluations(
            SQLiteDealEvaluationRepository(connection),
            market,
            ROOT / "resources" / "deal_policy.v1.json",
            ROOT / "resources" / "hardware_catalog.v1.json",
        )
        with patch.object(market, "comparables_in_city", wraps=market.comparables_in_city) as scan:
            service.execute(enabled_cities=("Экибастуз", "Астана"), as_of=NOW)
        assert sorted(call.args[0] for call in scan.call_args_list) == ["astana", "ekibastuz"]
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
        _insert(connection, "astana-only", price=20_000, city="astana")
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
        ).fetchall() == [(EVALUATOR_VERSION,), ("stage4b.1.0.1",)]
    finally:
        connection.close()


def test_no_cross_city_estimate_when_only_other_city_has_comparables(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "no-cross-city.sqlite3")
    try:
        _insert(connection, "target", price=100_000, detail=True)
        for index in range(4):
            _insert(connection, f"astana-{index}", price=140_000, city="astana")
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

    from ai_laptop_hunter.presentation.opportunities_panel import OpportunitiesPanel, _city_name

    app = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "ui.sqlite3")
    try:
        _setup(connection)
        _insert(connection, "target-two", price=90_000, detail=True)
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        repository = SQLiteDealEvaluationRepository(connection)
        assert repository.count_opportunities("hot") == 0  # Legacy rating is 99.
        assert repository.count_opportunities("potential") == 2
        current_decision = repository.current_decision("target")
        assert current_decision is not None
        assert current_decision.band == "potential"
        assert current_decision.asking_price_minor is not None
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
        assert _city_name("ekibastuz") == "Экибастуз"
        assert table.model().index(0, 6).data() == "—"  # Source city is absent in this fixture.
        assert "Цена продавца:" in detail.toPlainText()
        assert "Подготовка:" in detail.toPlainText()
        assert "Маржа" in detail.toPlainText()
        assert "Неизвестно:" in detail.toPlainText()
        assert "Состояние не проверено структурно" in detail.toPlainText()
        assert "Риск продавца" not in detail.toPlainText()
        assert "нет устойчивого идентификатора" not in detail.toPlainText()
        assert _batch_count(connection) == before
        connection.execute(
            """INSERT INTO advertisements (
                   listing_id, source_url, title, first_seen_at, last_seen_at, status,
                   eligibility_status
               ) VALUES ('actual-hot', 'https://www.olx.kz/d/actual-hot', 'Actual Hot',
                         '2026-09-29', '2026-09-29', 'active', 'eligible')"""
        )
        snapshot_id = connection.execute(
            """INSERT INTO listing_snapshots (
                   listing_id, observed_at, content_hash, title, photo_urls_json
               ) VALUES ('actual-hot', '2026-09-29', 'actual-hot-snapshot', 'Actual Hot', '[]')"""
        ).lastrowid
        connection.execute(
            "UPDATE advertisements SET current_snapshot_id=? WHERE listing_id='actual-hot'",
            (snapshot_id,),
        )
        connection.execute(
            """INSERT INTO market_summaries (
                 listing_id, city_key, first_seen_at, last_seen_at, title_sha256,
                 evidence_quality, parser_version, catalog_version, knowledge_version,
                 last_run_id, search_bounds_known, bounded_newest_first, source_scope
               ) VALUES ('actual-hot', 'ekibastuz', '2026-09-29', '2026-09-29', 'hash',
                         'ambiguous', 'test', '1', '1', 'test', 1, 0, 'private_verified')"""
        )
        provenance = json.dumps({
            "condition_source": "structured",
            "evaluation_evidence": {
                "schema_version": "1",
                "candidate": {
                    "listing_id": "actual-hot", "city_key": "ekibastuz",
                    "asking_price_minor": None, "currency_code": None,
                    "economic_currency_code": "KZT", "price_unit": "minor",
                    "hardware": {
                        "cpu": None, "gpu": None, "gpu_kind": None, "ram_gb": None,
                        "ssd_gb": None, "brand": None, "family": None,
                        "device_class": None, "exact_model_key": None,
                    },
                    "eligibility_status": "eligible", "snapshot_id": snapshot_id,
                    "market_run_id": "test", "is_gaming": None,
                    "market_dependency_sha256": SQLiteMarketSummaryRepository(
                        connection
                    ).semantic_fingerprint("ekibastuz"),
                    "known_charger_cost_minor": None, "known_extra_costs_minor": 0,
                    "summary_parser_version": "test", "summary_catalog_version": "1",
                    "summary_knowledge_version": "1", "summary_evidence_quality": "ambiguous",
                    "summary_title_sha256": "hash", "source_scope": "private_verified",
                },
                "condition": {"analyzer_version": None},
                "seller": {
                    "seller_type": None, "commercial_score": None,
                    "commercial_confidence": None,
                },
                "market_estimate": None,
            },
        })
        connection.execute(
            """INSERT INTO deal_evaluations (
                   batch_id, listing_id, snapshot_id, market_run_id, eligible, band,
                   liquidity, liquidity_source,
                   condition_confidence, condition_risk, seller_risk,
                   hard_reject_reasons_json, reserve_reasons_json,
                   unknown_reasons_json, provenance_json
               ) VALUES (1, 'actual-hot', ?, 'test', 1, 'hot', 'fast', 'family_prior',
                         'high', 'low', 'low', '[]', '[]', '[]',
                         ?)""",
            (snapshot_id, provenance),
        )
        connection.commit()
        assert repository.count_opportunities("hot") == 1  # No numeric rating on this row.
        connection.execute(
            "UPDATE advertisements SET status = 'removed' WHERE listing_id = 'actual-hot'"
        )
        connection.commit()
        assert repository.count_opportunities("hot") == 0
        _service(connection).execute(enabled_cities=("Астана",), as_of=NOW)
        from ai_laptop_hunter.infrastructure.repositories.listings import (
            ListingFilters,
            SQLiteListingRepository,
        )

        listings = SQLiteListingRepository(connection)
        listing = next(
            item for item in listings.page_current()
            if item.listing_id == "target"
        )
        # Adding another private market observation changed A2.1's city fingerprint;
        # the frozen target verdict is no longer current even though it was not reevaluated.
        assert listing.system_band is None
        assert listings.count_current(filters=ListingFilters(system_band="potential")) == 0
        assert repository.current_decision("target") is None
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


def test_stage7a_freezes_full_actual_evidence_and_ignores_later_mutable_state(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "immutable-evidence.sqlite3")
    try:
        _setup(connection)
        seller_id = _link_seller(connection, "target")
        connection.execute(
            "UPDATE sellers SET seller_type = 'private', commercial_score = 15, "
            "commercial_confidence = 0.95 WHERE internal_id = ?",
            (seller_id,),
        )
        connection.commit()
        snapshot_id = int(
            connection.execute(
                "SELECT MAX(id) FROM listing_snapshots WHERE listing_id = 'target'"
            ).fetchone()[0]
        )
        _condition_analysis(
            connection, snapshot_id, "слабая батарея; не слабая батарея; без зарядки"
        )
        evaluations = SQLiteDealEvaluationRepository(connection)
        market = SQLiteMarketSummaryRepository(connection)
        source = evaluations.current_inputs(("Экибастуз",))[0]
        condition = _current_condition(source)
        seller = _current_seller_risk(source, 0.8)
        estimate = QuickSaleMarketEstimator(
            load_deal_policy(ROOT / "resources/deal_policy.v1.json"),
            load_hardware_catalog(ROOT / "resources/hardware_catalog.v1.json"),
        ).estimate(source.market_candidate, market.comparables_in_city(source.city_key), as_of=NOW)
        assert estimate is not None
        service = RefreshDealEvaluations(
            evaluations,
            market,
            ROOT / "resources/deal_policy.v1.json",
            ROOT / "resources/hardware_catalog.v1.json",
            0.8,
        )
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        original = connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone()[0]
        evidence = json.loads(original)["evaluation_evidence"]
        assert evidence["schema_version"] == "1"
        candidate = evidence["candidate"]
        assert candidate["listing_id"] == "target"
        assert candidate["city_key"] == "ekibastuz"
        assert candidate["asking_price_minor"] == 100000
        assert (
            candidate["currency_code"],
            candidate["economic_currency_code"],
            candidate["price_unit"],
        ) == ("KZT", "KZT", "minor")
        assert candidate["hardware"] == asdict(HARDWARE)
        assert candidate["eligibility_status"] == "eligible"
        assert (candidate["snapshot_id"], candidate["market_run_id"]) == (snapshot_id, "run-one")
        assert candidate["summary_parser_version"] == "parser-1"
        assert candidate["summary_title_sha256"] == "title-hash"
        assert evidence["condition"] == {
            "signals": list(condition.signals),
            "confidence": condition.confidence,
            "source": condition.source,
            "analyzer_version": ANALYZER_VERSION,
            "source_sha256": hashlib.sha256(
                str(source.condition_evidence_json).encode("utf-8")
            ).hexdigest(),
            "parser_version": condition.parser_version,
            "reason_codes": list(condition.reason_codes),
            "conflicts": list(condition.conflicts),
        }
        assert condition.signals and condition.conflicts
        assert evidence["seller"] == {
            "risk": seller.risk,
            "risk_source": seller.source,
            "seller_type": None,
            "commercial_score": None,
            "commercial_confidence": None,
            "confidence_threshold": None,
        }
        assert evidence["market_estimate"] == json.loads(json.dumps(asdict(estimate)))
        assert set(evidence["market_estimate"]) == {
            "quick_sale_low",
            "quick_sale_base",
            "quick_sale_high",
            "comparator_level",
            "physical_comparable_count",
            "effective_sample_size",
            "excluded_outlier_count",
            "market_confidence",
            "q50",
            "q80",
            "price_spread_ratio",
            "comparable_listing_ids",
            "level_counts",
            "coverage_limited",
            "coverage_reasons",
            "exclusion_counts",
        }
        for private_text in ("слабая батарея", "экран разбит", "private/photo", "https://"):
            assert private_text not in original
        connection.execute(
            "UPDATE market_summaries SET asking_price_minor = 300000, cpu = 'changed'"
        )
        connection.execute("UPDATE sellers SET seller_type = 'commercial', commercial_score = 99")
        connection.execute("UPDATE advertisements SET title = 'Changed', current_price_minor = 1")
        connection.commit()
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1))
        assert connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE id = 1"
        ).fetchone() == (original,)
    finally:
        connection.close()


def test_market_run_id_is_audit_only_for_evaluation_fingerprint(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "run-id-fingerprint.sqlite3")
    try:
        _setup(connection)
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        original_provenance = connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone()[0]
        original_evidence = json.loads(original_provenance)["evaluation_evidence"]
        assert original_evidence["candidate"]["market_run_id"] == "run-one"

        connection.execute(
            "UPDATE market_summaries SET last_run_id = 'run-two' WHERE listing_id = 'target'"
        )
        connection.commit()
        assert not service.execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1))
        assert _batch_count(connection) == 1
        assert connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone() == (original_provenance,)

        connection.execute(
            "UPDATE market_summaries SET ram_gb = 32 WHERE listing_id = 'target'"
        )
        connection.commit()
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=2))
        assert _batch_count(connection) == 2
        latest = connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE listing_id = 'target' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        latest_evidence = json.loads(latest)["evaluation_evidence"]
        assert latest_evidence["candidate"]["market_run_id"] == "run-two"
        assert latest_evidence["candidate"]["hardware"]["ram_gb"] == 32
    finally:
        connection.close()


@pytest.mark.parametrize("currency", ["KZT", "USD"])
def test_stage7a_missing_estimate_and_currency_semantics_are_explicit(
    tmp_path: Path,
    currency: str,
) -> None:
    connection = initialize_database(tmp_path / "unknown-evidence.sqlite3")
    try:
        _insert(connection, "target", price=100000, detail=True)
        connection.execute("UPDATE market_summaries SET currency_code = ?", (currency,))
        connection.commit()
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        evidence = json.loads(
            connection.execute("SELECT provenance_json FROM deal_evaluations").fetchone()[0]
        )["evaluation_evidence"]
        assert evidence["market_estimate"] is None
        assert evidence["candidate"]["currency_code"] == currency
        assert evidence["candidate"]["asking_price_minor"] == (
            100000 if currency == "KZT" else None
        )
        assert evidence["seller"]["confidence_threshold"] is None
    finally:
        connection.close()


def test_stage7a_first_upgrade_then_dedup_preserves_deterministic_results(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "upgrade-version.sqlite3")
    try:
        _setup(connection)
        repository = SQLiteDealEvaluationRepository(connection)
        source = repository.current_inputs(("Экибастуз",))[0]
        policy = load_deal_policy(ROOT / "resources/deal_policy.v1.json")
        catalog = load_hardware_catalog(ROOT / "resources/hardware_catalog.v1.json")
        estimate = QuickSaleMarketEstimator(policy, catalog).estimate(
            source.market_candidate,
            SQLiteMarketSummaryRepository(connection).comparables_in_city(source.city_key),
            as_of=NOW,
        )
        condition = _current_condition(source)
        seller = _current_seller_risk(source, None)
        candidate = DealCandidate(
            source.listing_id,
            source.asking_price_minor,
            estimate,
            source.hardware,
            SellerEligibility(source.eligibility_status),
            condition.confidence,
            seller.risk,
            condition_signals=condition.signals,
        )
        expected = evaluate_deal_batch((candidate,), policy, catalog)[0]
        # Genuine pre-Stage7 contract: same business inputs/results, old evaluator, no evidence.
        version = EvaluationVersion(
            "stage4b.1.0.0",
            "1",
            hashlib.sha256((ROOT / "resources/deal_policy.v1.json").read_bytes()).hexdigest(),
            "1",
            hashlib.sha256((ROOT / "resources/hardware_catalog.v1.json").read_bytes()).hexdigest(),
        )
        # Match the actual old refresh fingerprint contract, without evaluation_evidence.
        provenance: dict[str, object] = {
            "condition_source": condition.source,
            "condition_analyzer_version": source.condition_analyzer_version,
            "condition_parser_version": condition.parser_version,
            "condition_reason_codes": condition.reason_codes,
            "condition_conflicts": condition.conflicts,
            "seller_risk_source": seller.source,
            "seller_type": seller.seller_type,
            "seller_commercial_score": seller.commercial_score,
            "seller_commercial_confidence": seller.commercial_confidence,
        }
        legacy_market = (
            None
            if estimate is None
            else {
                "low": estimate.quick_sale_low,
                "base": estimate.quick_sale_base,
                "high": estimate.quick_sale_high,
                "confidence": estimate.market_confidence,
                "comparable_ids": estimate.comparable_listing_ids,
                "coverage_limited": estimate.coverage_limited,
                "coverage_reasons": estimate.coverage_reasons,
            }
        )
        payload = {
            "version": asdict(version),
            "scope": {"mode": "enabled_cities", "cities": ("ekibastuz",)},
            "candidates": [
                {
                    "listing_id": source.listing_id,
                    "city": source.city_key,
                    "asking_price_minor": source.asking_price_minor,
                    "hardware": asdict(source.hardware),
                    "eligibility": source.eligibility_status,
                    "market": legacy_market,
                    "condition_signals": candidate.condition_signals,
                    "condition_confidence": candidate.condition_confidence,
                    "seller_risk": candidate.seller_risk,
                    "provenance": provenance,
                }
            ],
            "failed_listing_ids": [],
        }
        legacy_digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest()
        assert repository.append_batch(
            evaluated_at=NOW,
            enabled_cities=("ekibastuz",),
            input_sha256=legacy_digest,
            version=version,
            rows=((source, expected, provenance),),
        )
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert not service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        for hours in (0.1, 1, 6, 24):
            assert not service.execute(
                enabled_cities=("Экибастуз",), as_of=NOW + timedelta(hours=hours)
            )
        assert _batch_count(connection) == 2
        cursor = connection.execute("SELECT * FROM deal_evaluations ORDER BY id")
        old, new = cursor.fetchall()
        columns = [column[0] for column in cursor.description]
        for index, column in enumerate(columns):
            if column not in {"id", "batch_id", "provenance_json"}:
                assert old[index] == new[index], column
        assert "evaluation_evidence" not in json.loads(old[-1])
        assert json.loads(new[-1])["evaluation_evidence"]["schema_version"] == "1"
        assert connection.execute(
            "SELECT evaluator_version FROM deal_evaluation_batches ORDER BY id"
        ).fetchall() == [("stage4b.1.0.0",), (EVALUATOR_VERSION,)]
        # Identity includes evidence schema and metadata even if decision values are unchanged.
        with patch(
            "ai_laptop_hunter.application.deal_evaluation_refresh.EVALUATION_EVIDENCE_SCHEMA_VERSION",
            "2",
        ):
            assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
            assert not service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        connection.execute("UPDATE market_summaries SET last_run_id = 'different-run'")
        connection.commit()
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
    finally:
        connection.close()
