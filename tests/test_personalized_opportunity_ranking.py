"""Stage 8B read-side opt-in, fail-closed coverage and global pagination."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_shadow_personalization import _selected

from ai_laptop_hunter.application.personalization_model import (
    PersonalizationCandidate,
    PersonalizationPrediction,
)
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.personalization import ListingLabel
from ai_laptop_hunter.infrastructure.personalization_artifacts import PersonalizationArtifactStore
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.repositories.shadow_predictions import (
    SQLiteShadowPredictionRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database

ROOT = Path(__file__).parents[1]
HOT = ["hot-a", "hot-b", "hot-c", "hot-d"]
POTENTIAL = ["potential-a", "potential-b"]


def _batch(connection: sqlite3.Connection) -> int:
    cursor = connection.execute(
        """INSERT INTO deal_evaluation_batches (
            evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
            hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
        ) VALUES ('2026-10-02T00:00:00+00:00', 'test', '1', ?, '1', ?, '{}', ?)""",
        ("a" * 64, "b" * 64, "c" * 64),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def _market_summary(connection: sqlite3.Connection, listing_id: str) -> None:
    connection.execute(
        """INSERT INTO market_summaries (
            listing_id, city_key, first_seen_at, last_seen_at, title_sha256,
            evidence_quality, parser_version, catalog_version, knowledge_version,
            last_run_id, search_bounds_known, bounded_newest_first, source_scope
        ) VALUES (?, 'ekibastuz', '2026-10-01', '2026-10-01', 'hash',
                  'ambiguous', 'test', '1', '1', 'test', 1, 0, 'private_verified')
        ON CONFLICT(listing_id) DO NOTHING""",
        (listing_id,),
    )


def _evaluation(
    connection: sqlite3.Connection,
    batch_id: int,
    listing_id: str,
    *,
    band: str | None = "hot",
    eligible: int = 1,
    margin: int = 100,
    liquidity: str = "fast",
    confidence: str = "high",
    condition_risk: str = "low",
    seller_risk: str = "low",
) -> None:
    _market_summary(connection, listing_id)
    snapshot_row = connection.execute(
        "SELECT current_snapshot_id FROM advertisements WHERE listing_id=?", (listing_id,)
    ).fetchone()
    snapshot_id = snapshot_row[0]
    if snapshot_id is None:
        snapshot_id = connection.execute(
            """INSERT INTO listing_snapshots (
                listing_id, observed_at, content_hash, title, photo_urls_json
            ) SELECT listing_id, last_seen_at, 'snapshot-' || listing_id, title, '[]'
              FROM advertisements WHERE listing_id=?""",
            (listing_id,),
        ).lastrowid
        connection.execute(
            "UPDATE advertisements SET current_snapshot_id=? WHERE listing_id=?",
            (snapshot_id, listing_id),
        )
    market = connection.execute(
        """SELECT city_key, asking_price_minor, currency_code, cpu, gpu, gpu_kind,
                  ram_gb, ssd_gb, brand, family, device_class, exact_model_key,
                  evidence_quality, parser_version, catalog_version, knowledge_version,
                  source_scope
           FROM market_summaries WHERE listing_id=?""",
        (listing_id,),
    ).fetchone()
    seller_eligibility = connection.execute(
        """SELECT CASE WHEN s.whitelist_status=1 THEN 'eligible'
                        WHEN s.blacklist_status=1
                          OR (s.internal_id IS NULL AND a.eligibility_status='filtered_blacklist')
                          THEN 'filtered_blacklist'
                        ELSE 'eligible' END
           FROM advertisements a LEFT JOIN sellers s ON s.internal_id=a.seller_id
           WHERE a.listing_id=?""",
        (listing_id,),
    ).fetchone()[0]
    provenance = json.dumps({
        "evaluation_evidence": {
            "schema_version": "1",
            "candidate": {
                "listing_id": listing_id,
                "city_key": market[0],
                "asking_price_minor": market[1] if market[2] == "KZT" else None,
                "currency_code": market[2],
                "economic_currency_code": "KZT",
                "price_unit": "minor",
                "hardware": dict(zip(
                    ("cpu", "gpu", "gpu_kind", "ram_gb", "ssd_gb", "brand", "family",
                     "device_class", "exact_model_key"), market[3:12], strict=True
                )),
                "eligibility_status": seller_eligibility,
                "snapshot_id": snapshot_id,
                "market_run_id": "test",
                "market_dependency_sha256": SQLiteMarketSummaryRepository(
                    connection
                ).semantic_fingerprint(market[0]),
                "is_gaming": None,
                "known_charger_cost_minor": None,
                "known_extra_costs_minor": 0,
                "summary_parser_version": market[13],
                "summary_catalog_version": market[14],
                "summary_knowledge_version": market[15],
                "summary_evidence_quality": market[12],
                "summary_title_sha256": "hash",
                "source_scope": market[16],
            },
            "condition": {"analyzer_version": None},
            "seller": {
                "seller_type": None, "commercial_score": None,
                "commercial_confidence": None,
            },
            "market_estimate": None,
        }
    })
    connection.execute(
        """INSERT INTO deal_evaluations (
            batch_id, listing_id, snapshot_id, market_run_id, eligible, band,
            margin_base_minor, liquidity, liquidity_source, condition_confidence,
            final_confidence, condition_risk, seller_risk, hard_reject_reasons_json,
            reserve_reasons_json, unknown_reasons_json, provenance_json
        ) VALUES (?, ?, ?, 'test', ?, ?, ?, ?, 'family_prior', 'high', ?, ?, ?, ?,
                  '[]', '[]', ?)""",
        (batch_id, listing_id, snapshot_id, eligible, band, margin, liquidity, confidence,
         condition_risk, seller_risk, '["defect"]' if band == "bad" else '[]', provenance),
    )


@pytest.fixture
def database(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = initialize_database(tmp_path / "ranking.sqlite3")
    batch_id = _batch(connection)
    rows = [*HOT, *POTENTIAL, "ordinary", "bad", "excluded", "removed", "blocked"]
    for listing_id in rows:
        connection.execute(
            """INSERT INTO advertisements (
                listing_id, source_url, title, first_seen_at, last_seen_at, status,
                eligibility_status, model, manufacturer, cpu, location_text
            ) VALUES (?, ?, ?, '2026-10-01', '2026-10-01', ?, ?, ?, ?, ?, ?)""",
            (listing_id, f"https://example.test/{listing_id}", f"Laptop {listing_id}",
             "removed" if listing_id == "removed" else "active",
             "filtered_blacklist" if listing_id == "blocked" else "unknown_seller"
             if listing_id == "hot-c" else "eligible",
             "ThinkPad", "Lenovo", "Core i5", "Ekibastuz"),
        )
        _market_summary(connection, listing_id)
    for index, listing_id in enumerate(rows):
        band = ("potential" if listing_id in POTENTIAL else listing_id
                if listing_id in {"ordinary", "bad"} else None
                if listing_id == "excluded" else "hot")
        _evaluation(connection, batch_id, listing_id, band=band,
                    eligible=int(listing_id != "excluded"), margin=100 - index)
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()


def _repository(
    connection: sqlite3.Connection, root: Path, *, enabled: bool = True
) -> SQLiteDealEvaluationRepository:
    return SQLiteDealEvaluationRepository(
        connection, personalization_store=PersonalizationArtifactStore(root),
        personalized_ranking_enabled=enabled,
    )


def _ids(
    repository: SQLiteDealEvaluationRepository,
    band: str = "hot",
    query: str = "",
    *,
    limit: int = 100,
    offset: int = 0,
) -> list[str]:
    return [item.listing_id for item in repository.page_opportunities(
        band, query, limit=limit, offset=offset
    )]


def _predictions(
    connection: sqlite3.Connection,
    artifact_id: str,
    probabilities: dict[str, tuple[float, float, float, float]],
) -> None:
    from test_deal_evaluation_persistence import NOW

    repository = SQLiteShadowPredictionRepository(connection)
    for evaluation in repository.pending_current(artifact_id):
        if evaluation.listing_id not in probabilities:
            continue
        values = probabilities[evaluation.listing_id]
        label = tuple(ListingLabel)[max(range(4), key=lambda i: values[i])]
        repository.append(evaluation, artifact_id, PersonalizationPrediction(
            probabilities=values, predicted_class=label
        ), NOW)


def _reverse_predictions(connection: sqlite3.Connection, artifact_id: str) -> None:
    _predictions(connection, artifact_id, dict(zip(
        HOT, [(0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 1.0, 0.0),
              (0.0, 1.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0)], strict=True
    )))


def test_off_is_exact_and_does_not_even_read_selection(
    database: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = _selected(tmp_path)
    _reverse_predictions(database, artifact.artifact_id)
    monkeypatch.setattr(PersonalizationArtifactStore, "selection", Mock(side_effect=AssertionError))
    baseline = SQLiteDealEvaluationRepository(database)
    disabled = _repository(database, tmp_path, enabled=False)
    assert disabled.page_opportunities("hot") == baseline.page_opportunities("hot")
    assert _ids(disabled) == HOT


@pytest.mark.parametrize("state", [
    "no_selection", "saved_only", "corrupt_selection", "missing_artifact", "corrupt_artifact",
    "incompatible_artifact", "zero_predictions", "no_store", "deep_selection", "deep_artifact",
])
def test_unavailable_personalization_falls_back_exactly(
    database: sqlite3.Connection, tmp_path: Path, state: str
) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    if state not in {"no_selection", "no_store"}:
        artifact = _selected(tmp_path)
        if state != "zero_predictions":
            _reverse_predictions(database, artifact.artifact_id)
        path = tmp_path / "personalization/artifacts" / f"{artifact.artifact_id}.json"
        if state == "saved_only":
            store.rollback()
        elif state == "corrupt_selection":
            (tmp_path / "personalization/selection.json").write_bytes(b"{bad")
        elif state == "deep_selection":
            (tmp_path / "personalization/selection.json").write_text(
                "[" * 10000 + "0" + "]" * 10000, encoding="utf-8"
            )
        elif state == "deep_artifact":
            path.write_text("[" * 10000 + "0" + "]" * 10000, encoding="utf-8")
        elif state == "missing_artifact":
            path.unlink()
        elif state == "corrupt_artifact":
            path.write_bytes(b"{bad")
        elif state == "incompatible_artifact":
            value = json.loads(path.read_bytes())
            value["content"]["feature_schema_version"] = "999"
            path.write_text(json.dumps(value), encoding="utf-8")
    repository = (_repository(database, tmp_path) if state != "no_store" else
                  SQLiteDealEvaluationRepository(database, personalized_ranking_enabled=True))
    baseline = SQLiteDealEvaluationRepository(database)
    assert repository.page_opportunities("hot") == baseline.page_opportunities("hot")
    assert _ids(repository, limit=2) + _ids(repository, limit=2, offset=2) == HOT


def test_incomplete_coverage_outside_first_page_falls_back_for_every_page(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    artifact = _selected(tmp_path)
    _predictions(database, artifact.artifact_id, {
        "hot-a": (0.0, 0.0, 0.0, 1.0), "hot-b": (1.0, 0.0, 0.0, 0.0),
        "hot-c": (1.0, 0.0, 0.0, 0.0),
    })
    repository = _repository(database, tmp_path)
    assert _ids(repository, limit=2) + _ids(repository, limit=2, offset=2) == HOT


def test_complete_coverage_orders_globally_and_preserves_projection_and_counts(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    artifact = _selected(tmp_path)
    _reverse_predictions(database, artifact.artifact_id)
    repository = _repository(database, tmp_path)
    baseline = SQLiteDealEvaluationRepository(database)
    expected = list(reversed(HOT))
    assert _ids(repository) == expected
    pages = _ids(repository, limit=2) + _ids(repository, limit=2, offset=2)
    assert pages == expected and len(set(pages)) == 4
    assert _ids(repository, limit=2, offset=4) == []
    assert repository.count_opportunities("hot") == baseline.count_opportunities("hot") == 4
    assert {item.listing_id: item for item in repository.page_opportunities("hot")} == {
        item.listing_id: item for item in baseline.page_opportunities("hot")
    }


def test_expected_ordinal_not_predicted_class_probability_is_authoritative(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    artifact = _selected(tmp_path)
    # Hot argmax with a lower expectation than Potential argmax.
    _predictions(database, artifact.artifact_id, {
        "hot-a": (0.5, 0.0, 0.0, 0.5),  # 1.5
        "hot-b": (0.25, 0.75, 0.0, 0.0),  # 2.25
        "hot-c": (0.0, 0.0, 1.0, 0.0),  # 1
        "hot-d": (0.0, 0.0, 0.0, 1.0),  # 0
    })
    assert _ids(_repository(database, tmp_path)) == ["hot-b", "hot-a", "hot-c", "hot-d"]


def test_equal_score_uses_all_original_tiebreakers(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    # Separate groups exercise liquidity, margin, confidence, condition/seller risk,
    # listing recency and finally identity. Evaluated-at belongs to the one current batch.
    batch_id = int(database.execute("SELECT MAX(id) FROM deal_evaluation_batches").fetchone()[0])
    variants = [
        ("tier-0", "fast", 200, "high", "low", "low"),
        ("tier-1", "fast", 200, "high", "low", "low"),
        ("tier-2", "fast", 200, "high", "low", "low"),
        ("tier-3", "fast", 200, "high", "low", "medium"),
        ("tier-4", "fast", 200, "high", "medium", "low"),
        ("tier-5", "fast", 200, "medium", "low", "low"),
        ("tier-6", "fast", 150, "high", "low", "low"),
        ("tier-7", "normal", 300, "high", "low", "low"),
        ("tier-8", "unknown", 300, "high", "low", "low"),
        ("tier-9", "slow", 300, "high", "low", "low"),
    ]
    for identity, *_ in reversed(variants):
        database.execute(
            """INSERT INTO advertisements (listing_id, source_url, title, first_seen_at,
                last_seen_at, status, eligibility_status) VALUES (?, ?, ?, '2026-10-01', ?,
                'active', 'eligible')""",
            (identity, f"https://example.test/{identity}", identity,
             "2026-10-02" if identity == "tier-0" else "2026-10-01"),
        )
        _market_summary(database, identity)
    for identity, liquidity, margin, confidence, condition, seller in reversed(variants):
        _evaluation(database, batch_id, identity, margin=margin, liquidity=liquidity,
                    confidence=confidence, condition_risk=condition, seller_risk=seller)
    database.commit()
    artifact = _selected(tmp_path)
    baseline = SQLiteDealEvaluationRepository(database)
    before = baseline.page_opportunities("hot", "tier")
    assert [item.listing_id for item in before] == [row[0] for row in variants]
    _predictions(database, artifact.artifact_id, {
        item.listing_id: (0.5, 0.0, 0.0, 0.5) if index % 2 else (0.0, 0.5, 0.5, 0.0)
        for index, item in enumerate(before)
    })
    assert _repository(database, tmp_path).page_opportunities("hot", "tier") == before


def test_bands_and_all_authoritative_filters_are_unchanged(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    artifact = _selected(tmp_path)
    _reverse_predictions(database, artifact.artifact_id)
    _predictions(database, artifact.artifact_id, {
        "potential-a": (0.0, 0.0, 0.0, 1.0), "potential-b": (1.0, 0.0, 0.0, 0.0),
        "ordinary": (1.0, 0.0, 0.0, 0.0), "bad": (1.0, 0.0, 0.0, 0.0),
        "removed": (1.0, 0.0, 0.0, 0.0), "blocked": (1.0, 0.0, 0.0, 0.0),
    })
    repository = _repository(database, tmp_path)
    assert _ids(repository) == list(reversed(HOT))
    assert _ids(repository, "potential") == list(reversed(POTENTIAL))
    for band in ("hot", "potential"):
        baseline = SQLiteDealEvaluationRepository(database)
        for query in ("", "Lenovo", "ThinkPad", "Core i5", "Ekibastuz", "missing", " hot-b "):
            assert set(_ids(repository, band, query)) == set(_ids(baseline, band, query))
            assert repository.count_opportunities(band, query) == baseline.count_opportunities(
                band, query
            )
    for band in ("ordinary", "bad"):
        with pytest.raises(ValueError, match="Unsupported opportunity band"):
            repository.page_opportunities(band)


def test_coverage_uses_search_scope_and_each_band_independently(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    artifact = _selected(tmp_path)
    _predictions(database, artifact.artifact_id, {
        "hot-a": (0.0, 0.0, 0.0, 1.0), "hot-b": (1.0, 0.0, 0.0, 0.0),
    })
    repository = _repository(database, tmp_path)
    database.execute("UPDATE advertisements SET model = 'matched' WHERE listing_id IN (?, ?)",
                     ("hot-a", "hot-b"))
    database.commit()
    query = " matched "
    assert _ids(repository) == HOT  # Incomplete full band.
    pages = (_ids(repository, query=query, limit=1)
             + _ids(repository, query=query, limit=1, offset=1))
    assert pages == ["hot-b", "hot-a"]
    assert repository.count_opportunities("hot", query) == 2
    assert _ids(repository, "potential") == POTENTIAL


def test_other_artifact_and_stale_evaluation_never_supply_coverage(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    first = _selected(tmp_path)
    _reverse_predictions(database, first.artifact_id)
    second = _selected(tmp_path, "b")
    repository = _repository(database, tmp_path)
    assert _ids(repository) == HOT
    _reverse_predictions(database, second.artifact_id)
    assert _ids(repository) == list(reversed(HOT))
    batch_id = _batch(database)
    for index, listing_id in enumerate(HOT):
        _evaluation(database, batch_id, listing_id, margin=100 - index)
    database.commit()
    assert _ids(repository) == HOT  # Same listing identities, different exact evaluation IDs.
    _reverse_predictions(database, second.artifact_id)
    assert _ids(repository) == list(reversed(HOT))
    PersonalizationArtifactStore(tmp_path).rollback()
    assert _ids(repository) == HOT  # Old selected artifact has only stale evaluation records.


@pytest.mark.parametrize("defect", ["schema", "probability", "sum", "class", "identity"])
def test_invalid_durable_record_fails_closed(
    database: sqlite3.Connection, tmp_path: Path, defect: str
) -> None:
    artifact = _selected(tmp_path)
    # Simulate externally damaged optional storage, bypassing append-only/SQL checks
    # only inside this synthetic test database.
    database.execute("DROP TRIGGER shadow_matching_evaluation")
    database.execute("PRAGMA ignore_check_constraints = ON")
    _reverse_predictions(database, artifact.artifact_id)
    # Insert invalid data in the first place; historical prediction UPDATE is never used.
    batch_id = _batch(database)
    for index, identity in enumerate(HOT):
        _evaluation(database, batch_id, identity, margin=100 - index)
    database.commit()
    for index, (evaluation_id, identity) in enumerate(database.execute(
        "SELECT id, listing_id FROM deal_evaluations WHERE batch_id = ?", (batch_id,)
    ).fetchall()):
        hot = index / 3
        bad = 1 - hot
        label = "hot" if hot >= bad else "bad"
        database.execute(
            """INSERT INTO personalization_shadow_predictions (
                deal_evaluation_id, listing_id, artifact_id, artifact_schema_version,
                feature_schema_version, predicted_class, hot, potential, ordinary, bad, predicted_at
            ) VALUES (?, ?, ?, '1', ?, ?, ?, 0, 0, ?, '2026-10-02T00:00:00+00:00')""",
            (evaluation_id, "wrong" if index == 3 and defect == "identity" else identity,
             artifact.artifact_id, "999" if index == 3 and defect == "schema" else "1",
             "bad" if index == 3 and defect == "class" else label,
             2.0 if index == 3 and defect == "probability" else hot,
             0.5 if index == 3 and defect == "sum" else bad),
        )
    database.commit()
    assert _ids(_repository(database, tmp_path)) == HOT


def test_missing_shadow_storage_keeps_ui_read_path_usable(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    _selected(tmp_path)
    database.execute("ALTER TABLE personalization_shadow_predictions RENAME TO unavailable_shadow")
    assert _ids(_repository(database, tmp_path)) == HOT


def test_reads_never_infer_or_write_any_runtime_or_human_state(
    database: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = _selected(tmp_path)
    _reverse_predictions(database, artifact.artifact_id)
    before = tuple(database.iterdump())
    selection = (tmp_path / "personalization/selection.json").read_bytes()
    monkeypatch.setattr(PersonalizationCandidate, "predict", Mock(side_effect=AssertionError))
    monkeypatch.setattr(
        "ai_laptop_hunter.application.personalization_features.extract_personalization_features",
        Mock(side_effect=AssertionError),
    )
    repository = _repository(database, tmp_path)
    assert _ids(repository) == list(reversed(HOT))
    assert repository.count_opportunities("hot") == 4
    assert tuple(database.iterdump()) == before
    assert (tmp_path / "personalization/selection.json").read_bytes() == selection


@pytest.mark.parametrize("value", ["true", "false", '"true"', "1"])
def test_config_requires_an_explicit_boolean_opt_in(tmp_path: Path, value: str) -> None:
    default = ROOT / "config/default.toml"
    assert load_settings(default).personalization.ranking_enabled is False
    local = tmp_path / "local.toml"
    local.write_text(f"[personalization]\nranking_enabled = {value}\n", encoding="utf-8")
    if value in {"true", "false"}:
        settings = load_settings(default, local)
        assert settings.personalization.ranking_enabled is (value == "true")
        assert settings.chrome_collector == load_settings(default).chrome_collector
        assert settings.search == load_settings(default).search
    else:
        with pytest.raises(ConfigurationError):
            load_settings(default, local)


def test_actual_read_path_imports_no_trainer_or_ml_dependencies(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    artifact = _selected(tmp_path)
    _reverse_predictions(database, artifact.artifact_id)
    script = textwrap.dedent("""
        import importlib.abc
        import sqlite3
        import sys
        from pathlib import Path
        forbidden = {'sklearn', 'numpy', 'scipy', 'joblib', 'threadpoolctl', 'narwhals'}
        class Guard(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if (fullname.split('.')[0] in forbidden
                        or fullname.endswith('personalization_training')):
                    raise AssertionError('Forbidden import: ' + fullname)
                return None
        sys.meta_path.insert(0, Guard())
        sys.path.insert(0, sys.argv[1])
        from ai_laptop_hunter.infrastructure.personalization_artifacts import (
            PersonalizationArtifactStore)
        from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
            SQLiteDealEvaluationRepository)
        from ai_laptop_hunter.application.personalization_model import PersonalizationCandidate
        def forbidden_predict(*args, **kwargs):
            raise AssertionError('Fresh inference attempted')
        PersonalizationCandidate.predict = forbidden_predict
        with sqlite3.connect(sys.argv[2]) as connection:
            repository = SQLiteDealEvaluationRepository(connection,
                personalization_store=PersonalizationArtifactStore(Path(sys.argv[3])),
                personalized_ranking_enabled=True)
            assert [item.listing_id for item in repository.page_opportunities('hot')] == [
                'hot-d', 'hot-c', 'hot-b', 'hot-a']
        assert not forbidden.intersection(sys.modules)
        assert 'ai_laptop_hunter.application.personalization_training' not in sys.modules
    """)
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(ROOT / "src"),
         str(tmp_path / "ranking.sqlite3"), str(tmp_path)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("unavailable", [False, True])
def test_opportunity_panel_uses_global_personalized_pages(
    database: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    unavailable: bool,
) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation import opportunities_panel

    app = QApplication.instance() or QApplication([])
    artifact = _selected(tmp_path)
    _reverse_predictions(database, artifact.artifact_id)
    if unavailable:
        (tmp_path / "personalization/artifacts" / f"{artifact.artifact_id}.json").unlink()
    monkeypatch.setattr(opportunities_panel, "_PAGE_SIZE", 2)
    panel = opportunities_panel.OpportunitiesPanel(
        _repository(database, tmp_path), band="hot", empty_message="Empty"
    )
    def visible_ids() -> list[str]:
        identities = []
        for index in range(panel._model.rowCount()):
            item = panel._model.item_at(index)
            assert item is not None
            identities.append(item.listing_id)
        return identities

    try:
        assert visible_ids() == (HOT[:2] if unavailable else ["hot-d", "hot-c"])
        panel._next.click()
        app.processEvents()
        assert visible_ids() == (HOT[2:] if unavailable else ["hot-b", "hot-a"])
        panel._search.setText("hot-b")
        app.processEvents()
        assert panel._model.rowCount() == 1
        assert visible_ids() == ["hot-b"]
    finally:
        panel.close()


@pytest.mark.parametrize("enabled", [False, True])
def test_startup_wires_only_the_dashboard_repository_to_explicit_config(
    database: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    from test_main_startup import _runtime_paths

    from ai_laptop_hunter.presentation import main as main_module

    artifact = _selected(tmp_path)
    _reverse_predictions(database, artifact.artifact_id)
    local = tmp_path / "local.toml"
    local.write_text(
        f"[personalization]\nranking_enabled = {str(enabled).lower()}\n", encoding="utf-8"
    )
    runtime = replace(
        _runtime_paths(tmp_path, local),
        hardware_catalog=ROOT / "resources/hardware_catalog.v1.json",
        deal_policy=ROOT / "resources/deal_policy.v1.json",
    )
    monkeypatch.setattr(main_module, "resolve_runtime_paths", lambda: runtime)
    monkeypatch.setattr(sys, "argv", ["hunter"])
    monkeypatch.setattr(main_module, "initialize_database", lambda _path: database)
    monkeypatch.setattr(main_module, "import_legacy_database", Mock(return_value=Mock(source=None)))
    # Isolate external workers, timers, credentials and event loop while executing the
    # real startup/config/repository wiring. No background jobs or network are started.
    for name in (
        "configure_logging", "apply_application_theme", "SingleInstanceGuard",
        "AnalysisWorkerRuntime", "DealEvaluationRuntime", "ChromeCollectorRuntime",
        "TelegramBotClient", "TelegramCredentialStore", "TelegramDeliveryRuntime",
        "BackupService", "ChromeExtensionSetup", "TelegramSetupService", "FirstRunService",
        "DesktopLifecycle", "WindowsNotificationDispatcher", "_NotificationWakeBridge",
        "SearchScheduler", "QTimer",
    ):
        monkeypatch.setattr(main_module, name, Mock())
    monkeypatch.setattr(
        main_module, "QApplication", Mock(return_value=Mock(exec=Mock(return_value=0)))
    )
    observed: list[list[str]] = []

    def dashboard(*args: object, **kwargs: object) -> Mock:
        repository = args[4]
        assert isinstance(repository, SQLiteDealEvaluationRepository)
        assert kwargs["personalized_ranking_enabled"] is enabled
        assert isinstance(kwargs["personalization_store"], PersonalizationArtifactStore)
        from ai_laptop_hunter.application.personalization_health import (
            EvaluateProspectiveShadowHealth,
        )
        assert isinstance(kwargs["personalization_health"], EvaluateProspectiveShadowHealth)
        observed.append(_ids(repository))
        return Mock()

    monkeypatch.setattr(main_module, "DashboardWindow", dashboard)
    assert main_module.main() == 0
    assert observed == [list(reversed(HOT)) if enabled else HOT]
