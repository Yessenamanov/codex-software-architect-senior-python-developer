import sqlite3
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from ai_laptop_hunter.application.collector_run import CollectorRunCoordinator
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.application.market_summary import ObserveMarketSummary
from ai_laptop_hunter.application.quick_sale_market import EstimateQuickSaleForListing
from ai_laptop_hunter.application.summary_detail_plan import PlanSummaryDetails
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.listings import ListingSummary
from ai_laptop_hunter.domain.quick_sale import QuickSaleMarketEstimator
from ai_laptop_hunter.domain.summary_pre_rank import SummaryPreRanker
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    DetailAttemptStartedMessage,
    DetailPlanMessage,
    ListingAcceptedMessage,
    ListingDetailMessage,
    ListingDetailPayload,
    ListingSummaryMessage,
    ListingSummaryPayload,
    RunStartedMessage,
    SearchDefinition,
    SearchPageCompleteMessage,
    SearchPageVerifiedMessage,
    SummaryAckMessage,
    SummaryPhaseCompleteMessage,
)
from ai_laptop_hunter.infrastructure.knowledge_base.json_file import load_knowledge_base
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog

NOW = datetime(2026, 9, 28, 9, 0, tzinfo=UTC)
ROOT = Path(__file__).parents[1]
TITLE = "Dell Latitude 7420 Intel Core i5-1135G7 Intel Iris Xe 16 GB RAM 512 GB SSD"


def _coordinator(connection: sqlite3.Connection, times: list[datetime]) -> CollectorRunCoordinator:
    listings = SQLiteListingRepository(connection)
    market = SQLiteMarketSummaryRepository(connection)
    catalog = load_hardware_catalog(ROOT / "resources" / "hardware_catalog.v1.json")
    policy = load_deal_policy(ROOT / "resources" / "deal_policy.v1.json")
    observer = ObserveMarketSummary(
        market,
        catalog,
        load_knowledge_base(ROOT / "resources" / "knowledge_base.json"),
    )
    return CollectorRunCoordinator(
        listings,
        IngestOlxListing(listings),
        allowed_cities=("Экибастуз",),
        market_observer=observer,
        summary_planner=PlanSummaryDetails(
            market, QuickSaleMarketEstimator(policy, catalog), SummaryPreRanker(policy)
        ),
        clock=lambda: times[0],
    )


def _start(
    coordinator: CollectorRunCoordinator, run_id: str, *, max_detail_pages: int = 10
) -> None:
    request = coordinator.create_run_request(
        (
            SearchDefinition(
                search_id="notebooks",
                url=(
                    "https://www.olx.kz/list/q-notebook/?search%5Border%5D=created_at%3Adesc"
                    "&search%5Bfilter_float_price%3Afrom%5D=50000"
                    "&search%5Bfilter_float_price%3Ato%5D=250000"
                    "&search%5Bprivate_business%5D=private"
                ),
            ),
        ),
        NOW + timedelta(days=1),
        max_detail_pages=max_detail_pages,
        navigation_timeout_ms=30_000,
        minimum_delay_ms=1_000,
        run_id=run_id,
    )
    coordinator.handle(
        RunStartedMessage(
            type="run_started",
            protocol_version=PROTOCOL_VERSION,
            request_id=f"started-{run_id}",
            run_id=run_id,
        )
    )

    coordinator.handle(SearchPageVerifiedMessage(
        type="search_page_verified", protocol_version=PROTOCOL_VERSION,
        request_id=f"verified-{run_id}", run_id=run_id,
        search_id="notebooks", page_number=1, page_url=request.searches[0].url,
        private_active=True, business_active=False, all_active=False,
    ))


def _summary(
    run_id: str,
    *,
    listing_id: str = "fixture1",
    price: str = "175 000 тг.",
    title: str = TITLE,
    city: str = "Экибастуз - Сегодня",
) -> ListingSummaryMessage:
    return ListingSummaryMessage(
        type="listing_summary",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"summary-{run_id}-{listing_id}",
        run_id=run_id,
        search_id="notebooks",
        parser_contract_version="olx.kz-2026-10-03.1",
        observed_at=NOW,
        listing=ListingSummaryPayload(
            listing_id=listing_id,
            listing_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
            title=title,
            price_text=price,
            location_date_text=city,
            preview_image_url="https://fixture.apollo.olxcdn.com/preview.jpg",
        ),
    )


def _detail(run_id: str) -> ListingDetailMessage:
    return ListingDetailMessage(
        type="listing_detail",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"detail-{run_id}",
        run_id=run_id,
        parser_contract_version="olx.kz-2026-10-03.1",
        observed_at=NOW,
        listing=ListingDetailPayload(
            listing_id="fixture1",
            listing_url="https://www.olx.kz/d/obyavlenie/example-IDfixture1.html",
            title=TITLE,
            price_text="175 000 тг.",
            description="Private description",
            published_at_text="Today",
            photo_urls=("https://fixture.apollo.olxcdn.com/private.jpg",),
        ),
    )


def _plan(coordinator: CollectorRunCoordinator, run_id: str, count: int = 1) -> DetailPlanMessage:
    coordinator.handle(SearchPageCompleteMessage(
        type="search_page_complete", protocol_version=PROTOCOL_VERSION,
        request_id=f"page-complete-{run_id}", run_id=run_id,
        page_number=1, discovered_count=count, has_next_page=False,
    ))
    result = coordinator.handle(SummaryPhaseCompleteMessage(
        type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
        request_id=f"phase-{run_id}", run_id=run_id, discovered_count=count,
    ))
    assert isinstance(result, DetailPlanMessage)
    return result


def test_first_summary_and_repeated_unchanged_summary_update_one_market_row(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "market.sqlite3")
    times = [NOW]
    first = _coordinator(connection, times)
    _start(first, "first")
    disposition = first.handle(_summary("first"))
    assert isinstance(disposition, SummaryAckMessage)
    assert _plan(first, "first").listing_ids == ("fixture1",)
    _deliver_detail(first, _detail("first"))

    times[0] = NOW + timedelta(hours=1)
    second = _coordinator(connection, times)
    _start(second, "second")
    unchanged = second.handle(_summary("second"))
    assert isinstance(unchanged, SummaryAckMessage)
    assert _plan(second, "second").listing_ids == ()
    row = connection.execute(
        """SELECT city_key, asking_price_minor, currency_code, first_seen_at,
                  last_seen_at, title_sha256, cpu, gpu, gpu_kind, ram_gb, ssd_gb,
                  brand, family, device_class, exact_model_key, evidence_quality,
                  last_run_id, search_minimum_price_minor, search_maximum_price_minor,
                  search_bounds_known, bounded_newest_first FROM market_summaries"""
    ).fetchone()

    assert connection.execute("SELECT COUNT(*) FROM market_summaries").fetchone() == (1,)
    assert row[:6] == (
        "ekibastuz",
        175_000,
        "KZT",
        NOW.isoformat(timespec="seconds"),
        times[0].isoformat(timespec="seconds"),
        sha256(TITLE.encode()).hexdigest(),
    )
    assert row[6:14] == (
        "Intel Core i5-1135G7",
        "Intel Iris Xe Graphics",
        "integrated",
        16,
        512,
        "Dell",
        "Latitude",
        "business",
    )
    assert row[14] is not None and row[15:] == (
        "exact_summary",
        "second",
        50_000,
        250_000,
        1,
        1,
    )
    columns = {item[1] for item in connection.execute("PRAGMA table_info(market_summaries)")}
    assert not columns & {"title", "source_url", "description", "photo_urls_json", "seller_data"}
    assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (1,)
    connection.close()


def test_price_change_updates_current_ask_without_new_comparable(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market.sqlite3")
    times = [NOW]
    coordinator = _coordinator(connection, times)
    _start(coordinator, "first")
    coordinator.handle(_summary("first"))
    times[0] += timedelta(minutes=15)
    second = _coordinator(connection, times)
    _start(second, "second")
    second.handle(_summary("second", price="160 000 тг."))

    assert connection.execute(
        "SELECT asking_price_minor, last_run_id FROM market_summaries"
    ).fetchone() == (160_000, "second")
    assert len(SQLiteMarketSummaryRepository(connection).comparables_in_city("ekibastuz")) == 1
    connection.close()


def test_unknown_hardware_is_not_guessed_and_disappearance_is_not_sale(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market.sqlite3")
    coordinator = _coordinator(connection, [NOW])
    _start(coordinator, "first")
    disposition = coordinator.handle(
        _summary("first", title="Laptop 3050 16 GB RAM")
    )
    assert isinstance(disposition, SummaryAckMessage)
    assert connection.execute(
        "SELECT city_key, cpu, gpu, family, evidence_quality FROM market_summaries"
    ).fetchone() == ("ekibastuz", None, None, None, "ambiguous")
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)

    next_run = _coordinator(connection, [NOW + timedelta(days=1)])
    _start(next_run, "later")
    next_run.handle(_summary("later", listing_id="fixture2"))
    assert connection.execute(
        "SELECT last_run_id FROM market_summaries WHERE listing_id = 'fixture1'"
    ).fetchone() == ("first",)
    assert "status" not in {
        item[1] for item in connection.execute("PRAGMA table_info(market_summaries)")
    }
    connection.close()


def test_only_enabled_city_summaries_enter_market_evidence(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market.sqlite3")
    coordinator = _coordinator(connection, [NOW])
    _start(coordinator, "geography")

    outside = coordinator.handle(
        _summary("geography", listing_id="outside", city="Астана - Сегодня")
    )
    assert isinstance(outside, SummaryAckMessage)
    assert connection.execute("SELECT COUNT(*) FROM market_summaries").fetchone() == (0,)

    inside = coordinator.handle(_summary("geography", listing_id="inside"))
    assert isinstance(inside, SummaryAckMessage)
    assert _plan(coordinator, "geography", count=2).listing_ids == ("inside",)
    assert connection.execute("SELECT listing_id, city_key FROM market_summaries").fetchall() == [
        ("inside", "ekibastuz")
    ]
    connection.close()


def test_in_city_summary_updates_market_after_detail_target_is_exhausted(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market.sqlite3")
    coordinator = _coordinator(connection, [NOW])
    _start(coordinator, "bounded", max_detail_pages=1)
    first = coordinator.handle(_summary("bounded"))
    assert isinstance(first, SummaryAckMessage)

    later = coordinator.handle(_summary("bounded", listing_id="later"))
    assert isinstance(later, SummaryAckMessage)
    assert _plan(coordinator, "bounded", count=2).listing_ids == ("fixture1", "later")
    _deliver_detail(coordinator, _detail("bounded"))
    assert connection.execute(
        "SELECT listing_id FROM market_summaries ORDER BY listing_id"
    ).fetchall() == [("fixture1",), ("later",)]
    connection.close()


def test_city_normalization_and_private_automatic_filter_are_neutral(tmp_path: Path) -> None:
    assert normalize_city("  Экибастуз, район - Сегодня  ") == "ekibastuz"
    assert (
        len(
            {normalize_city(city) for city in ("Экибастуз", "Павлодар", "Аксу", "Астана", "Алматы")}
        )
        == 5
    )
    connection = initialize_database(tmp_path / "market.sqlite3")
    coordinator = _coordinator(connection, [NOW])
    _start(coordinator, "first")
    coordinator.handle(_summary("first"))
    _plan(coordinator, "first")
    _deliver_detail(coordinator, _detail("first"))
    connection.execute(
        "UPDATE advertisements SET eligibility_status = 'filtered_commercial' "
        "WHERE listing_id = 'fixture1'"
    )
    connection.commit()

    comparables = SQLiteMarketSummaryRepository(connection).comparables_in_city("ekibastuz")
    assert len(comparables) == 1
    assert comparables[0].eligibility_status == "eligible"
    connection.close()


def test_ambiguous_title_keeps_cpu_and_gpu_unknown(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market.sqlite3")
    coordinator = _coordinator(connection, [NOW])
    _start(coordinator, "ambiguous")
    coordinator.handle(
        _summary(
            "ambiguous",
            title=(
                "Dell Latitude 7420 Intel Core i5-1135G7 i7-1165G7 "
                "NVIDIA RTX3050Ti RTX3060 16 GB RAM 512 GB SSD"
            ),
        )
    )
    assert connection.execute(
        "SELECT cpu, gpu, exact_model_key, evidence_quality FROM market_summaries"
    ).fetchone() == (None, None, None, "ambiguous")
    connection.close()


def test_persisted_same_city_estimate_never_reads_seed_deals(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "market.sqlite3")
    coordinator = _coordinator(connection, [NOW])
    _start(coordinator, "market")
    for listing_id in ("candidate", "a", "b", "c", "d"):
        coordinator.handle(_summary("market", listing_id=listing_id))
    connection.execute(
        """INSERT INTO deals (model, currency_code, status, created_at, updated_at)
           VALUES ('Seed', 'KZT', 'closed_sold', '2026-09-01', '2026-09-01')"""
    )
    connection.commit()
    catalog = load_hardware_catalog(ROOT / "resources" / "hardware_catalog.v1.json")
    estimator = QuickSaleMarketEstimator(
        load_deal_policy(ROOT / "resources" / "deal_policy.v1.json"), catalog
    )
    market = SQLiteMarketSummaryRepository(connection)

    estimate = EstimateQuickSaleForListing(market, estimator).execute("candidate", as_of=NOW)

    assert estimate is not None
    assert estimate.comparator_level == "A"
    assert estimate.physical_comparable_count == 4
    assert estimate.comparable_listing_ids == ("a", "b", "c", "d")
    assert estimate.coverage_limited is True
    assert market.candidate("missing") is None
    connection.close()


@pytest.mark.parametrize("budget", [2, 5, 10])
def test_ranked_plan_uses_all_summaries_and_preserves_strict_detail_flow(
    tmp_path: Path, budget: int
) -> None:
    connection = initialize_database(tmp_path / "ranked.sqlite3")
    coordinator = _coordinator(connection, [NOW])
    _start(coordinator, "ranked", max_detail_pages=budget)
    summaries = (
        _summary("ranked", listing_id="weak", price="150 000 тг."),
        _summary("ranked", listing_id="unknownFirst", title="Notebook"),
        *(_summary("ranked", listing_id=f"known{index}", price="100 000 тг.")
          for index in range(9)),
        _summary("ranked", listing_id="unknownSecond", title="Notebook"),
        _summary("ranked", listing_id="strong", price="60 000 тг."),
        _summary("ranked", listing_id="outside", city="Астана - Сегодня"),
    )
    for summary in summaries:
        assert isinstance(coordinator.handle(summary), SummaryAckMessage)
    assert coordinator.snapshot().state == "summary"
    assert connection.execute("SELECT COUNT(*) FROM market_summaries").fetchone() == (13,)
    before_plan = list(connection.iterdump())
    before_changes = connection.total_changes
    plan = _plan(coordinator, "ranked", count=len(summaries))
    reserve = 2 * budget
    slots = 2 if reserve >= 10 else int(reserve >= 5)
    exploit = ("strong",) + tuple(f"known{index}" for index in range(9)) + ("weak",)
    expected = exploit[:reserve - slots] + ("unknownFirst", "unknownSecond")[:slots]
    assert plan.listing_ids == expected
    assert plan.target_processed_count == budget
    assert plan.max_detail_attempts == 2 * budget + 2
    assert connection.total_changes == before_changes
    assert list(connection.iterdump()) == before_plan
    assert connection.execute("SELECT COUNT(*) FROM deal_evaluations").fetchone() == (0,)

    def detail_for(listing_id: str) -> ListingDetailMessage:
        summary = next(item.listing for item in summaries if item.listing.listing_id == listing_id)
        detail = _detail("ranked")
        return detail.model_copy(update={"listing": detail.listing.model_copy(update={
            "listing_id": listing_id,
            "listing_url": summary.listing_url,
            "title": summary.title,
            "price_text": summary.price_text,
        })})

    _attempt(coordinator, "ranked", expected[0])
    before_snapshot = coordinator.snapshot()
    with pytest.raises(SourceContractError, match="out of order"):
        coordinator.handle(detail_for(expected[1]))
    with pytest.raises(SourceContractError, match="unrequested"):
        coordinator.handle(detail_for("outside"))
    assert connection.total_changes == before_changes
    assert list(connection.iterdump()) == before_plan
    assert coordinator.snapshot() == before_snapshot
    for index, listing_id in enumerate(expected[:budget]):
        if index:
            _attempt(coordinator, "ranked", listing_id)
        accepted = coordinator.handle(detail_for(listing_id))
        assert isinstance(accepted, ListingAcceptedMessage)
        assert accepted.counts_toward_limit
    assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (budget,)
    connection.close()


def test_planner_reads_each_city_once_and_never_pools_other_cities(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "city-ranking.sqlite3")
    coordinator = _coordinator(connection, [NOW])
    _start(coordinator, "cities")
    coordinator.handle(_summary("cities", listing_id="candidate"))
    catalog = load_hardware_catalog(ROOT / "resources" / "hardware_catalog.v1.json")
    policy = load_deal_policy(ROOT / "resources" / "deal_policy.v1.json")
    market = SQLiteMarketSummaryRepository(connection)
    observer = ObserveMarketSummary(
        market, catalog, load_knowledge_base(ROOT / "resources" / "knowledge_base.json")
    )
    for index in range(8):
        observer.execute(
            ListingSummary(
                f"other-city-{index}", "https://www.olx.kz/", TITLE, "500 000 тг.",
                "Астана - Сегодня", None,
            ),
            observed_at=NOW, run_id="older", source_parser_version="test",
            search_minimum_price_minor=None, search_maximum_price_minor=None,
            search_bounds_known=True, source_scope="private_verified",
        )
    assert EstimateQuickSaleForListing(
        market, QuickSaleMarketEstimator(policy, catalog)
    ).execute("candidate", as_of=NOW) is None
    assert _plan(coordinator, "cities").listing_ids == ("candidate",)
    queries: list[str] = []
    connection.set_trace_callback(queries.append)
    planner = PlanSummaryDetails(
        market, QuickSaleMarketEstimator(policy, catalog), SummaryPreRanker(policy)
    )
    summaries = tuple(
        ListingSummary(listing_id, "https://www.olx.kz/", TITLE, "175 000 тг.",
                       "Экибастуз - Сегодня", None)
        for listing_id in ("candidate", "missing")
    )
    before_changes = connection.total_changes
    assert planner.execute(summaries, max_detail_pages=5, as_of=NOW) == ("candidate", "missing")
    assert len([query for query in queries if "SELECT m.listing_id" in query]) == 1
    assert connection.total_changes == before_changes
    connection.close()



def _attempt(coordinator: CollectorRunCoordinator, run_id: str, listing_id: str) -> None:
    coordinator.handle(DetailAttemptStartedMessage(
        type="detail_attempt_started", protocol_version=PROTOCOL_VERSION,
        request_id=f"attempt-{run_id}-{listing_id}", run_id=run_id,
        listing_id=listing_id, attempt_number=1,
    ))


def _deliver_detail(
    coordinator: CollectorRunCoordinator, detail: ListingDetailMessage,
) -> object:
    _attempt(coordinator, detail.run_id, detail.listing.listing_id)
    return coordinator.handle(detail)
