"""Stage 7B source isolation, human identity selection and reproducible feature contract."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import FrozenInstanceError, asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from test_deal_evaluation_persistence import (
    HARDWARE,
    NOW,
    ROOT,
    _condition_analysis,
    _insert,
    _link_seller,
    _service,
    _setup,
)

from ai_laptop_hunter.application.deal_evaluation_refresh import RefreshDealEvaluations
from ai_laptop_hunter.application.personalization_dataset import (
    BuildPersonalizationDataset,
    chronological_split,
    dataset_fingerprint,
)
from ai_laptop_hunter.application.personalization_features import extract_personalization_features
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.personalization import (
    HumanLearningRow,
    ListingLabel,
    PersonalizationDataset,
    TargetDistribution,
)
from ai_laptop_hunter.infrastructure.migrations.runner import apply_migrations
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.repositories.personalization import (
    SQLitePersonalizationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    LabelReason,
    SQLiteRatingFeedbackRepository,
)

CUTOFF = NOW + timedelta(days=10)


@pytest.fixture
def database(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Real schema upgrade with legacy data, real frozen evaluator outputs and relabels."""
    connection = sqlite3.connect(tmp_path / "learning.sqlite3")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
    migrations = ROOT / "src/ai_laptop_hunter/infrastructure/migrations"
    for migration in sorted(migrations.glob("*.sql")):
        if migration.name.startswith("0013_"):
            break
        connection.executescript(migration.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (migration.name,))
        connection.commit()
    _insert(connection, "legacy", price=90_000)
    connection.execute(
        """INSERT INTO listing_label_events (listing_id, label, reason_code, notes, labelled_at)
           VALUES ('legacy', 'hot', 'price', 'private annotation', ?)""",
        (NOW.isoformat(),),
    )
    connection.commit()
    apply_migrations(connection)
    _setup(connection)
    for listing in ("second", "third", "fourth", "unlabelled"):
        _insert(connection, listing, price=100_000, detail=True)
    seller_id = _link_seller(connection, "target")
    connection.execute(
        "UPDATE sellers SET seller_type = 'private', commercial_score = 15, "
        "commercial_confidence = 0.95 WHERE internal_id = ?",
        (seller_id,),
    )
    # Exercise deterministic coverage indicators in the frozen estimate.
    connection.execute("UPDATE market_summaries SET bounded_newest_first = 1")
    connection.commit()
    snapshot = connection.execute(
        "SELECT current_snapshot_id FROM advertisements WHERE listing_id = 'target'"
    ).fetchone()[0]
    _condition_analysis(connection, snapshot, "слабая батарея; не слабая батарея; без зарядки")
    service = RefreshDealEvaluations(
        SQLiteDealEvaluationRepository(connection),
        SQLiteMarketSummaryRepository(connection),
        ROOT / "resources/deal_policy.v1.json",
        ROOT / "resources/hardware_catalog.v1.json",
        0.8,
    )
    assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
    for listing, label, day in (
        ("target", "bad", 1),
        ("second", "potential", 2),
        ("third", "ordinary", 3),
        ("fourth", "bad", 4),
        ("target", "hot", 5),
        ("second", "bad", 11),
    ):
        _event(connection, listing, label, NOW + timedelta(days=day))
    try:
        yield connection
    finally:
        connection.close()


def _evaluation_id(connection: sqlite3.Connection, listing: str = "target") -> int:
    return int(
        connection.execute(
            "SELECT id FROM deal_evaluations WHERE listing_id = ? ORDER BY id DESC LIMIT 1",
            (listing,),
        ).fetchone()[0]
    )


def _event(
    connection: sqlite3.Connection,
    listing: str,
    label: str,
    timestamp: datetime,
    *,
    evaluation_id: int | None = None,
) -> int:
    cursor = connection.execute(
        """INSERT INTO listing_label_events (
               listing_id, label, reason_code, notes, labelled_at, deal_evaluation_id
           ) VALUES (?, ?, 'other', 'human free text must never become features', ?, ?)""",
        (
            listing,
            label,
            timestamp.isoformat(),
            evaluation_id or _evaluation_id(connection, listing),
        ),
    )
    connection.commit()
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def _build(connection: sqlite3.Connection, cutoff: datetime = CUTOFF) -> PersonalizationDataset:
    return BuildPersonalizationDataset(SQLitePersonalizationRepository(connection)).execute(
        cutoff=cutoff
    )


def _target_row(connection: sqlite3.Connection) -> HumanLearningRow:
    return max(
        (
            row
            for row in SQLitePersonalizationRepository(connection).learning_rows()
            if row.listing_id == "target"
        ),
        key=lambda row: row.human_label_event_id,
    )


def _payload(row: HumanLearningRow) -> tuple[dict[str, Any], dict[str, Any]]:
    assert row.evaluation_json is not None and row.provenance_json is not None
    return json.loads(row.evaluation_json), json.loads(row.provenance_json)["evaluation_evidence"]


class _Source:
    def __init__(self, rows: tuple[HumanLearningRow, ...]) -> None:
        self.rows = rows

    def learning_rows(self) -> tuple[HumanLearningRow, ...]:
        return self.rows


def test_real_multi_listing_relabels_cutoff_and_stats(database: sqlite3.Connection) -> None:
    dataset = _build(database)
    assert dataset.dataset_schema_version == dataset.feature_schema_version == "1"
    assert [item.listing_id for item in dataset.examples] == ["second", "third", "fourth", "target"]
    assert [item.target for item in dataset.examples] == [
        ListingLabel.POTENTIAL,
        ListingLabel.ORDINARY,
        ListingLabel.BAD,
        ListingLabel.HOT,
    ]
    assert all(item.feature_schema_version == "1" for item in dataset.examples)
    assert all(item.training_evidence_version == "1" for item in dataset.examples)
    assert len(dataset.examples) == len({item.listing_id for item in dataset.examples}) == 4
    stats = dataset.stats
    assert (
        stats.total_human_label_events,
        stats.legacy_unbound_events_excluded,
        stats.bound_events_considered,
    ) == (6, 1, 5)
    assert (stats.distinct_listing_identities, stats.distinct_bound_listing_identities) == (5, 4)
    assert stats.usable_examples == 4 and stats.excluded_evidence == 0
    assert (
        stats.latest_target_distribution
        == stats.usable_target_distribution
        == TargetDistribution(1, 1, 1, 1)
    )
    assert stats.evidence_exclusion_reasons == ()
    assert all(item.listing_id not in {"legacy", "unlabelled"} for item in dataset.examples)
    later = _build(database, NOW + timedelta(days=12))
    assert next(i.target for i in later.examples if i.listing_id == "second") is ListingLabel.BAD
    assert len(later.examples) == 4


def test_v2_dataset_uses_only_frozen_evidence_and_can_select_ordinary_bad(
    database: sqlite3.Connection,
) -> None:
    builder = BuildPersonalizationDataset(SQLitePersonalizationRepository(database))
    dataset = builder.execute(
        cutoff=CUTOFF,
        training_evidence_version="2",
        targets=frozenset({ListingLabel.ORDINARY, ListingLabel.BAD}),
    )
    assert dataset.dataset_schema_version == "2"
    assert {item.target for item in dataset.examples} == {ListingLabel.ORDINARY, ListingLabel.BAD}
    assert all(item.training_evidence_version == "2" for item in dataset.examples)
    assert all(item.training_evidence_v2_json is not None for item in dataset.examples)
    before = {
        item.listing_id: json.loads(item.training_evidence_v2_json or "{}")
        for item in dataset.examples
    }
    database.execute(
        "UPDATE market_summaries SET cpu = 'Mutated CPU' WHERE listing_id IN ('third', 'fourth')"
    )
    database.execute(
        "UPDATE advertisements SET cpu = 'Mutated raw CPU' "
        "WHERE listing_id IN ('third', 'fourth')"
    )
    database.commit()
    after = builder.execute(
        cutoff=CUTOFF,
        training_evidence_version="2",
        targets=frozenset({ListingLabel.ORDINARY, ListingLabel.BAD}),
    )
    assert {
        item.listing_id: json.loads(item.training_evidence_v2_json or "{}")
        for item in after.examples
    } == before
    owner_excluded = builder.execute(
        cutoff=CUTOFF,
        training_evidence_version="2",
        targets=frozenset({ListingLabel.ORDINARY, ListingLabel.BAD}),
        exclude_owner_policy_rejects=True,
    )
    assert len(owner_excluded.examples) == len(dataset.examples)

    owner_row = _target_row(database)
    assert owner_row.provenance_json is not None
    owner_provenance = json.loads(owner_row.provenance_json)
    owner_provenance["training_evidence_v2"]["owner_policy"] = {
        "version": "1",
        "result": "rejected",
        "rule_id": "pre_m1_mac",
        "reason": "Правило владельца: Mac до M1 неинтересен",
    }
    deterministic_reject = BuildPersonalizationDataset(
        _Source((replace(owner_row, label="bad", provenance_json=json.dumps(owner_provenance)),))
    ).execute(
        cutoff=CUTOFF,
        training_evidence_version="2",
        targets=frozenset({ListingLabel.BAD}),
        exclude_owner_policy_rejects=True,
    )
    assert deterministic_reject.examples == ()
    assert deterministic_reject.stats.evidence_exclusion_reasons == (("owner_policy_reject", 1),)


def test_v1_history_is_not_v2_and_reconfirmation_on_v2_counts(database: sqlite3.Connection) -> None:
    repository = SQLiteRatingFeedbackRepository(database)
    builder = BuildPersonalizationDataset(SQLitePersonalizationRepository(database))
    original_progress = repository.progress()
    assert original_progress.training_evidence_v2_total == 4

    latest = _target_row(database)
    assert latest.deal_evaluation_id is not None
    cursor = database.execute(
        "SELECT * FROM deal_evaluations WHERE id = ?", (latest.deal_evaluation_id,)
    )
    column_names = [str(item[0]) for item in cursor.description]
    original_values = dict(zip(column_names, cursor.fetchone(), strict=True))
    provenance = json.loads(str(original_values["provenance_json"]))
    provenance.pop("training_evidence_v2")
    original_values.pop("id")
    batch_id = database.execute(
        """INSERT INTO deal_evaluation_batches (
               evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
               hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
           ) VALUES (?, 'historical-v1-fixture', '1', 'policy-fixture', '1', 'catalog-fixture',
                     '{}', 'historical-v1-fixture')""",
        (NOW.isoformat(),),
    ).lastrowid
    assert batch_id is not None
    original_values["batch_id"] = batch_id
    original_values["provenance_json"] = json.dumps(provenance)
    insert_columns = tuple(original_values)
    placeholders = ", ".join("?" for _ in insert_columns)
    inserted = database.execute(
        f"INSERT INTO deal_evaluations ({', '.join(insert_columns)}) VALUES ({placeholders})",
        tuple(original_values[column] for column in insert_columns),
    )
    assert inserted.lastrowid is not None
    _event(
        database,
        "target",
        "hot",
        NOW + timedelta(days=5, hours=1),
        evaluation_id=int(inserted.lastrowid),
    )
    database.commit()
    no_fabrication = builder.execute(cutoff=CUTOFF, training_evidence_version="2")
    assert all(item.listing_id != "target" for item in no_fabrication.examples)
    assert repository.progress().training_evidence_v2_total == 3

    # A fresh V2 evaluation can be explicitly confirmed without rewriting the V1 history.
    _insert(database, "new-comparable", price=145_000)
    assert _service(database).execute(
        enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1)
    )
    candidate = next(item for item in repository.list_candidates() if item.listing_id == "target")
    assert candidate.can_confirm_previous_rating
    assert candidate.deal_evaluation_id is not None and candidate.human_label_event_id is not None
    repository.confirm_previous_rating(
        candidate.listing_id, candidate.deal_evaluation_id, candidate.human_label_event_id
    )
    v2_dataset = builder.execute(cutoff=CUTOFF, training_evidence_version="2")
    target_examples = [item for item in v2_dataset.examples if item.listing_id == "target"]
    assert target_examples, (
        v2_dataset.stats.evidence_exclusion_reasons,
        [
            (
                row.human_label_event_id,
                row.deal_evaluation_id,
                row.labelled_at,
                row.evaluated_at,
                json.loads(row.provenance_json or "{}")
                .get("training_evidence_v2", {})
                .get("schema_version"),
            )
            for row in SQLitePersonalizationRepository(database).learning_rows()
            if row.listing_id == "target"
        ],
    )
    target = target_examples[0]
    assert target.deal_evaluation_id == candidate.deal_evaluation_id
    assert target.training_evidence_version == "2"
    assert repository.progress().training_evidence_v2_total == 4


def test_legacy_only_and_empty_dataset(database: sqlite3.Connection) -> None:
    dataset = _build(database, NOW)
    assert dataset.examples == ()
    assert dataset.stats.legacy_unbound_events_excluded == 1
    assert dataset.stats.distinct_listing_identities == 1
    split = chronological_split(dataset, cutoff=NOW)
    assert split.train == split.holdout == ()
    assert split.stats.identity_overlap_count == 0
    empty = BuildPersonalizationDataset(_Source(())).execute(cutoff=NOW)
    assert empty.stats.total_human_label_events == 0
    assert empty.fingerprint == dataset.fingerprint


def test_newer_unbound_event_never_shadows_bound_human_event(database: sqlite3.Connection) -> None:
    rows = SQLitePersonalizationRepository(database).learning_rows()
    unbound = replace(
        _target_row(database),
        human_label_event_id=1000,
        label="bad",
        labelled_at=(NOW + timedelta(days=9)).isoformat(),
        deal_evaluation_id=None,
        evaluation_listing_id=None,
        evaluated_at=None,
        eligible=None,
        evaluation_json=None,
        provenance_json=None,
    )
    dataset = BuildPersonalizationDataset(_Source((*rows, unbound))).execute(cutoff=CUTOFF)
    assert dataset.examples == _build(database).examples
    assert dataset.fingerprint == _build(database).fingerprint
    assert dataset.stats.legacy_unbound_events_excluded == 2


def test_real_stage7a_record_is_consumed_without_changing_label_behavior(
    database: sqlite3.Connection,
) -> None:
    repository = SQLiteRatingFeedbackRepository(database)
    repository.record(
        "target",
        _evaluation_id(database),
        ListingLabel.ORDINARY,
        LabelReason.HARDWARE,
        "Owner note",
        labelled_at=NOW + timedelta(days=6),
    )
    dataset = _build(database)
    example = next(i for i in dataset.examples if i.listing_id == "target")
    assert example.target is ListingLabel.ORDINARY
    assert len(dataset.examples) == 4
    assert (
        example.human_label_event_id
        == database.execute(
            "SELECT MAX(id) FROM listing_label_events WHERE listing_id = 'target'"
        ).fetchone()[0]
    )


def test_exact_old_link_survives_new_evaluations_and_listing_snapshots(
    database: sqlite3.Connection,
) -> None:
    before = _build(database)
    old_id = _evaluation_id(database)
    database.execute(
        "UPDATE market_summaries SET asking_price_minor = 70000 WHERE listing_id = 'target'"
    )
    database.commit()
    assert _service(database).execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(days=6))
    assert _evaluation_id(database) != old_id
    database.execute(
        """INSERT INTO listing_snapshots (
               listing_id, observed_at, content_hash, title, photo_urls_json)
           VALUES ('target', ?, 'newer', 'New snapshot', '[]')""",
        (CUTOFF.isoformat(),),
    )
    database.commit()
    assert _build(database) == before
    assert next(i.deal_evaluation_id for i in before.examples if i.listing_id == "target") == old_id


def test_relabel_to_new_exact_evaluation_changes_features_without_second_example(
    database: sqlite3.Connection,
) -> None:
    before = _build(database)
    database.execute(
        "UPDATE market_summaries SET asking_price_minor = 70000 WHERE listing_id = 'target'"
    )
    database.commit()
    assert _service(database).execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(days=6))
    new_id = _evaluation_id(database)
    event_id = _event(database, "target", "ordinary", NOW + timedelta(days=7), evaluation_id=new_id)
    after = _build(database)
    target = next(item for item in after.examples if item.listing_id == "target")
    assert target.human_label_event_id == event_id and target.deal_evaluation_id == new_id
    assert target.target is ListingLabel.ORDINARY and target.features.asking_price_minor == 70_000
    assert len(after.examples) == len(before.examples) == 4
    assert after.fingerprint != before.fingerprint


@pytest.mark.parametrize("mutable_table", ["advertisements", "market_summaries", "sellers"])
def test_mutable_tables_cannot_affect_features_or_fingerprint(
    database: sqlite3.Connection,
    mutable_table: str,
) -> None:
    before = _build(database)
    statements = {
        "advertisements": "UPDATE advertisements SET title='Changed', description='Changed', "
        "current_price_minor=1, status='removed', eligibility_status='filtered_commercial'",
        "market_summaries": "UPDATE market_summaries SET asking_price_minor=1, "
        "cpu='Changed', city_key='astana'",
        "sellers": "UPDATE sellers SET seller_type='commercial', "
        "commercial_score=99, commercial_confidence=1",
    }
    database.execute(statements[mutable_table])
    database.commit()
    assert _build(database) == before


def test_build_reads_only_allowed_tables_and_never_mutates_or_commits(
    database: sqlite3.Connection,
) -> None:
    allowed = {"listing_label_events", "deal_evaluations", "deal_evaluation_batches"}
    reads: set[str] = set()

    def authorize(
        action: int, arg1: str | None, arg2: str | None, db: str | None, trigger: str | None
    ) -> int:
        if action == sqlite3.SQLITE_READ:
            assert arg1 is not None
            reads.add(arg1)
            return sqlite3.SQLITE_OK if arg1 in allowed else sqlite3.SQLITE_DENY
        return (
            sqlite3.SQLITE_OK
            if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION)
            else sqlite3.SQLITE_DENY
        )

    before = database.total_changes
    database.execute(
        "UPDATE advertisements SET title='uncommitted caller edit' WHERE listing_id='target'"
    )
    assert database.in_transaction
    changes = database.total_changes
    database.set_authorizer(authorize)
    try:
        assert _build(database).stats.usable_examples == 4
        assert database.total_changes == changes == before + 1
        assert database.in_transaction
        assert reads == allowed
    finally:
        database.set_authorizer(None)
        database.rollback()
    assert (
        database.execute("SELECT title FROM advertisements WHERE listing_id='target'").fetchone()[0]
        != "uncommitted caller edit"
    )


def test_frozen_economics_market_hardware_condition_seller_extracted(
    database: sqlite3.Connection,
) -> None:
    row = _target_row(database)
    output, evidence = _payload(row)
    features = extract_personalization_features(output, evidence)
    economic_names = (
        "asking_price_minor",
        "quick_sale_low_minor",
        "quick_sale_base_minor",
        "quick_sale_high_minor",
        "baseline_reserve_minor",
        "unit_repair_reserve_minor",
        "charger_accessory_reserve_minor",
        "known_extra_costs_minor",
        "all_in_cost_minor",
        "margin_low_minor",
        "margin_base_minor",
        "margin_high_minor",
    )
    for name in economic_names:
        assert features.to_mapping()[name] == output[name]
    assert features.asking_price_minor == 100_000 and features.baseline_reserve_minor == 10_000
    assert features.charger_accessory_reserve_minor == 5_000
    for name, value in asdict(HARDWARE).items():
        assert features.to_mapping()[name] == value
    market = evidence["market_estimate"]
    assert market is not None
    for name in (
        "comparator_level",
        "physical_comparable_count",
        "effective_sample_size",
        "excluded_outlier_count",
        "q50",
        "q80",
        "price_spread_ratio",
        "coverage_limited",
    ):
        assert features.to_mapping()[name] == market[name]
    assert features.coverage_limited is True
    assert features.coverage_reasons == ("bounded_newest_first_page",)
    assert features.condition_signals == tuple(evidence["condition"]["signals"])
    assert features.condition_reason_codes == tuple(evidence["condition"]["reason_codes"])
    assert features.condition_conflicts == ("weak_battery",)
    assert features.condition_confidence == evidence["condition"]["confidence"]
    assert (features.seller_type, features.commercial_score, features.commercial_confidence) == (
        None,
        None,
        None,
    )
    assert features.seller_risk == evidence["seller"]["risk"]
    assert features.city_key == "ekibastuz" and features.summary_evidence_quality == "exact_summary"


def test_explicit_unknowns_do_not_become_zero_or_imputed(database: sqlite3.Connection) -> None:
    output, evidence = _payload(_target_row(database))
    for name in (
        "asking_price_minor",
        "quick_sale_low_minor",
        "quick_sale_base_minor",
        "quick_sale_high_minor",
        "margin_base_minor",
        "market_confidence",
    ):
        output[name] = None
    evidence["candidate"]["asking_price_minor"] = None
    evidence["candidate"]["source_scope"] = "legacy_unverified"
    evidence["market_estimate"] = None
    evidence["candidate"]["hardware"] = dict.fromkeys(asdict(HARDWARE))
    evidence["seller"].update(
        seller_type=None, commercial_score=None, commercial_confidence=None, risk="unknown"
    )
    output["seller_risk"] = "unknown"
    features = extract_personalization_features(output, evidence)
    for name in (
        "asking_price_minor",
        "quick_sale_low_minor",
        "margin_base_minor",
        "market_confidence",
        "comparator_level",
        "effective_sample_size",
        "coverage_limited",
        "coverage_reasons",
        "cpu",
        "ram_gb",
        "commercial_score",
        "commercial_confidence",
        "seller_type",
    ):
        assert features.to_mapping()[name] is None
    assert features.seller_risk == "unknown"


def test_predictive_allowlist_excludes_human_system_identity_and_raw_data(
    database: sqlite3.Connection,
) -> None:
    output, evidence = _payload(_target_row(database))
    clean = extract_personalization_features(output, evidence)
    forbidden = {
        "listing_id",
        "target",
        "label",
        "reason_code",
        "notes",
        "band",
        "system_band",
        "stronger_candidate_count",
        "title",
        "description",
        "source_url",
        "html",
        "photos",
        "photo_urls",
        "labelled_at",
        "evaluated_at",
        "snapshot_id",
        "comparable_listing_ids",
    }
    assert forbidden.isdisjoint(clean.to_mapping())
    for section in (
        output,
        evidence,
        evidence["candidate"],
        evidence["condition"],
        evidence["seller"],
    ):
        section.update(dict.fromkeys(forbidden, "sensitive raw annotation"))
    assert extract_personalization_features(output, evidence) == clean
    dataset = _build(database)
    system_band = database.execute(
        "SELECT band FROM deal_evaluations WHERE listing_id='target'"
    ).fetchone()[0]
    example = next(i for i in dataset.examples if i.listing_id == "target")
    assert example.target is ListingLabel.HOT and example.target != system_band
    assert "private annotation" not in json.dumps(asdict(dataset), default=str)


def test_feature_codes_order_categorical_types_and_immutability(
    database: sqlite3.Connection,
) -> None:
    output, evidence = _payload(_target_row(database))
    first = extract_personalization_features(output, evidence)
    evidence["condition"]["signals"] *= 2
    evidence["condition"]["signals"].reverse()
    evidence["market_estimate"]["coverage_reasons"] *= 2
    second = extract_personalization_features(dict(reversed(list(output.items()))), evidence)
    assert first == second
    mapping = first.to_mapping()
    assert list(mapping) == list(second.to_mapping())
    assert type(mapping["asking_price_minor"]) is int
    assert type(mapping["effective_sample_size"]) is float
    assert type(mapping["coverage_limited"]) is bool
    assert mapping["cpu"] == "Intel Core i5-1135G7"
    mapping["cpu"] = "Changed"
    assert first.cpu == "Intel Core i5-1135G7"
    with pytest.raises(FrozenInstanceError):
        setattr(first, "cpu", "Changed")  # noqa: B010 - exercise frozen runtime guard


def test_same_timestamp_durable_id_and_timezone_order(database: sqlite3.Connection) -> None:
    instant = NOW + timedelta(days=5)
    first = _event(database, "target", "ordinary", instant)
    second = _event(database, "target", "bad", instant.astimezone(timezone(timedelta(hours=5))))
    assert second > first
    dataset = _build(database, instant)
    example = next(i for i in dataset.examples if i.listing_id == "target")
    assert example.human_label_event_id == second and example.target is ListingLabel.BAD
    assert example.labelled_at == instant
    # A later inserted but earlier dated event must not defeat chronology.
    _event(database, "target", "hot", NOW + timedelta(days=1))
    rebuilt = _build(database, instant)
    assert rebuilt.examples == dataset.examples and rebuilt.fingerprint == dataset.fingerprint
    assert rebuilt.stats.bound_events_considered == dataset.stats.bound_events_considered + 1


def test_fingerprint_order_and_wall_clock_independence(database: sqlite3.Connection) -> None:
    rows = SQLitePersonalizationRepository(database).learning_rows()
    forward = BuildPersonalizationDataset(_Source(rows)).execute(cutoff=CUTOFF)
    reverse = BuildPersonalizationDataset(_Source(tuple(reversed(rows)))).execute(cutoff=CUTOFF)
    assert forward == reverse
    assert forward.fingerprint == dataset_fingerprint(reversed(forward.examples))
    assert len(forward.fingerprint) == 64
    assert forward.fingerprint == _build(database, CUTOFF + timedelta(hours=1)).fingerprint
    assert forward.fingerprint == _build(database).fingerprint


@pytest.mark.parametrize(
    "change",
    [
        "target",
        "event",
        "evaluation",
        "feature",
        "example_version",
        "feature_version",
        "selection_version",
    ],
)
def test_fingerprint_changes_on_contract_or_selected_identity_or_value(
    database: sqlite3.Connection,
    change: str,
) -> None:
    dataset = _build(database)
    item = dataset.examples[0]
    options: dict[str, str] = {}
    if change == "target":
        item = replace(item, target=ListingLabel.BAD)
    elif change == "event":
        item = replace(item, human_label_event_id=item.human_label_event_id + 100)
    elif change == "evaluation":
        item = replace(item, deal_evaluation_id=item.deal_evaluation_id + 100)
    elif change == "feature":
        item = replace(item, features=replace(item.features, cpu="Intel Core i7-1165G7"))
    elif change == "example_version":
        item = replace(item, feature_schema_version="2")
    elif change == "feature_version":
        options["feature_schema_version"] = "2"
    else:
        options["dataset_schema_version"] = "2"
    assert dataset_fingerprint((item, *dataset.examples[1:]), **options) != dataset.fingerprint


def test_chronological_boundary_and_relabels_never_overlap(database: sqlite3.Connection) -> None:
    dataset = _build(database)
    boundary = NOW + timedelta(days=3)
    split = chronological_split(dataset, cutoff=boundary)
    assert [item.listing_id for item in split.train] == ["second"]
    assert [item.listing_id for item in split.holdout] == ["third", "fourth", "target"]
    assert split.holdout[0].labelled_at == boundary
    assert split.stats.train_count == 1 and split.stats.holdout_count == 3
    assert split.stats.train_target_distribution == TargetDistribution(potential=1)
    assert split.stats.holdout_target_distribution == TargetDistribution(hot=1, ordinary=1, bad=1)
    assert split.stats.identity_overlap_count == 0
    assert "target" not in {item.listing_id for item in split.train}
    equivalent = chronological_split(
        dataset, cutoff=boundary.astimezone(timezone(timedelta(hours=5)))
    )
    assert split == equivalent
    assert split == chronological_split(dataset, cutoff=boundary)


def test_reject_duplicate_identity_and_naive_cutoffs(database: sqlite3.Connection) -> None:
    dataset = _build(database)
    invalid = replace(dataset, examples=(*dataset.examples, dataset.examples[0]))
    with pytest.raises(ValueError, match="unique listing"):
        chronological_split(invalid, cutoff=NOW)
    with pytest.raises(ValueError, match="unique listing"):
        dataset_fingerprint(invalid.examples)
    with pytest.raises(ValueError, match="timezone"):
        _build(database, datetime(2026, 10, 1))
    with pytest.raises(ValueError, match="timezone"):
        chronological_split(dataset, cutoff=datetime(2026, 10, 1))


@pytest.mark.parametrize(
    "damage",
    [
        "json",
        "list",
        "version",
        "missing_hardware",
        "missing_scalar",
        "wrong_type",
        "nan",
        "unknown_code",
        "raw_condition",
        "units",
        "identity",
        "market_partial",
        "boolean_number",
        "confidence",
    ],
)
def test_selected_malformed_evidence_excluded_with_reason_no_older_fallback(
    database: sqlite3.Connection,
    damage: str,
) -> None:
    rows = list(SQLitePersonalizationRepository(database).learning_rows())
    latest = _target_row(database)
    output, evidence = _payload(latest)
    reason = "malformed_evidence"
    if damage == "version":
        evidence["schema_version"] = "2"
        reason = "unsupported_evidence_version"
    elif damage == "missing_hardware":
        del evidence["candidate"]["hardware"]
    elif damage == "missing_scalar":
        del evidence["candidate"]["hardware"]["cpu"]
    elif damage == "wrong_type":
        evidence["candidate"]["hardware"]["ram_gb"] = "16"
    elif damage == "nan":
        evidence["market_estimate"]["effective_sample_size"] = float("nan")
    elif damage in {"unknown_code", "raw_condition"}:
        evidence["condition"]["signals"] = ["raw sentence or unsupported rule"]
    elif damage == "units":
        evidence["candidate"]["price_unit"] = "major"
        reason = "unsupported_economic_units"
    elif damage == "identity":
        evidence["candidate"]["listing_id"] = "someone-else"
        reason = "evidence_identity_mismatch"
    elif damage == "market_partial":
        evidence["market_estimate"] = {}
    elif damage == "boolean_number":
        evidence["candidate"]["hardware"]["ram_gb"] = True
    elif damage == "confidence":
        evidence["condition"]["confidence"] = "high"
        reason = "inconsistent_frozen_inputs"
    provenance = json.dumps({"evaluation_evidence": evidence})
    if damage == "json":
        provenance = "{broken"
    elif damage == "list":
        provenance = "[]"
    rows[rows.index(latest)] = replace(latest, provenance_json=provenance)
    dataset = BuildPersonalizationDataset(_Source(tuple(rows))).execute(cutoff=CUTOFF)
    assert len(dataset.examples) == 3
    assert all(item.listing_id != "target" for item in dataset.examples)
    assert dataset.stats.excluded_evidence == 1
    assert dataset.stats.evidence_exclusion_reasons == ((reason, 1),)
    assert dataset.stats.latest_target_distribution == TargetDistribution(1, 1, 1, 1)
    assert dataset.stats.usable_target_distribution == TargetDistribution(0, 1, 1, 1)


@pytest.mark.parametrize(
    "damage", ["link", "missing", "future", "ineligible", "target", "timestamp"]
)
def test_broken_binding_or_time_invariant_fails_closed(
    database: sqlite3.Connection, damage: str
) -> None:
    row = _target_row(database)
    if damage == "link":
        row = replace(row, evaluation_listing_id="other")
    elif damage == "missing":
        row = replace(row, evaluated_at=None)
    elif damage == "future":
        row = replace(row, evaluated_at=CUTOFF.isoformat())
    elif damage == "ineligible":
        row = replace(row, eligible=0)
    elif damage == "target":
        row = replace(row, label="system_prediction")
    else:
        row = replace(row, labelled_at="invalid")
    with pytest.raises(PersistenceError):
        BuildPersonalizationDataset(_Source((row,))).execute(cutoff=CUTOFF)
