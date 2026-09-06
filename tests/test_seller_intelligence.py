from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.application.seller_gate import SellerProcessingGate
from ai_laptop_hunter.application.seller_intelligence import (
    SellerIntelligenceService,
    SellerListingInput,
)
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.domain.sellers import (
    SellerEligibility,
    SellerIdentity,
    SellerIntelligencePolicy,
    SellerSignals,
    classify_seller,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database

NOW = datetime(2026, 8, 12, tzinfo=UTC)


def test_blacklisted_seller_filters_listing_before_expensive_pipeline(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        listings = SQLiteListingRepository(connection)
        sellers = SQLiteSellerRepository(connection)
        _record_listing(listings, "one")
        service = SellerIntelligenceService(sellers, _policy())
        identity = SellerIdentity(
            "olx.kz", profile_url="https://www.olx.kz/profile/one", display_name="Private"
        )
        first = service.evaluate(_seller_listing("one", identity), NOW)
        sellers.set_blacklist(1, "manual", NOW)
        _record_listing(listings, "two")
        gate = SellerProcessingGate(service)
        invoked: list[bool] = []
        decision = gate.process(_seller_listing("two", identity), NOW, lambda: invoked.append(True))

        assert first.eligibility is SellerEligibility.ELIGIBLE
        assert decision.eligibility is SellerEligibility.FILTERED_BLACKLIST
        assert invoked == []
        assert gate.metrics.ocr_jobs_avoided == 1
        assert connection.execute(
            "SELECT eligibility_status FROM advertisements WHERE listing_id = 'two'"
        ).fetchone() == ("filtered_blacklist",)
    finally:
        connection.close()


def test_whitelist_overrides_automatic_commercial_detection(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        listings = SQLiteListingRepository(connection)
        sellers = SQLiteSellerRepository(connection)
        service = SellerIntelligenceService(
            sellers,
            _policy(
                active_listing_threshold=1,
                laptop_listing_threshold=1,
                auto_ignore_score_threshold=50,
                auto_ignore_confidence_threshold=0.5,
            ),
        )
        identity = SellerIdentity("olx.kz", platform_seller_id="stable", display_name="Магазин")
        _record_listing(listings, "one")
        initial = service.evaluate(_seller_listing("one", identity), NOW)
        assert initial.eligibility is SellerEligibility.FILTERED_COMMERCIAL
        sellers.set_whitelist(1, NOW)
        _record_listing(listings, "two")
        decision = service.evaluate(_seller_listing("two", identity), NOW)

        assert decision.eligibility is SellerEligibility.ELIGIBLE
        assert decision.reason == "manual whitelist"
    finally:
        connection.close()


def test_commercial_score_is_deterministic_and_explainable() -> None:
    result = classify_seller(
        SellerSignals(
            total_seen_listings=12,
            active_seen_listings=12,
            laptop_listing_count=10,
            repeated_title_count=4,
            distinct_laptop_models=8,
            listings_last_30_days=12,
            commercial_indicators=("магазин",),
        ),
        _policy(),
    )

    assert result.commercial_score == 100
    assert result.commercial_confidence == 1
    assert len(result.reasons) == 6


def test_missing_seller_identity_is_safe_and_does_not_block_processing(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        listings = SQLiteListingRepository(connection)
        _record_listing(listings, "one")
        gate = SellerProcessingGate(
            SellerIntelligenceService(SQLiteSellerRepository(connection), _policy())
        )
        invoked: list[bool] = []
        decision = gate.process(_seller_listing("one", None), NOW, lambda: invoked.append(True))

        assert decision.eligibility is SellerEligibility.UNKNOWN_SELLER
        assert invoked == [True]
    finally:
        connection.close()


def test_same_seller_is_recognized_and_manual_status_survives_restart(tmp_path: Path) -> None:
    database_path = tmp_path / "app.sqlite3"
    identity = SellerIdentity(
        "olx.kz", profile_url="https://www.olx.kz/profile/same?tracking=ignored"
    )
    first_connection = initialize_database(database_path)
    try:
        listings = SQLiteListingRepository(first_connection)
        sellers = SQLiteSellerRepository(first_connection)
        _record_listing(listings, "one")
        SellerIntelligenceService(sellers, _policy()).evaluate(
            _seller_listing("one", identity), NOW
        )
        sellers.set_blacklist(1, "mass seller", NOW)
    finally:
        first_connection.close()

    second_connection = initialize_database(database_path)
    try:
        listings = SQLiteListingRepository(second_connection)
        _record_listing(listings, "two")
        decision = SellerIntelligenceService(
            SQLiteSellerRepository(second_connection), _policy()
        ).evaluate(
            _seller_listing(
                "two",
                SellerIdentity(
                    "olx.kz", profile_url="https://www.olx.kz/profile/same", display_name="Renamed"
                ),
            ),
            NOW,
        )

        assert decision.eligibility is SellerEligibility.FILTERED_BLACKLIST
        assert second_connection.execute("SELECT COUNT(*) FROM sellers").fetchone() == (1,)
    finally:
        second_connection.close()


def test_seller_list_reflects_manual_status_and_filtered_listing_count(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        listings = SQLiteListingRepository(connection)
        sellers = SQLiteSellerRepository(connection)
        identity = SellerIdentity("olx.kz", platform_seller_id="listed", display_name="Seller")
        _record_listing(listings, "one")
        SellerIntelligenceService(sellers, _policy()).evaluate(
            _seller_listing("one", identity), NOW
        )
        sellers.set_blacklist(1, "pawn shop", NOW)

        item = sellers.list_sellers("blacklist")[0]

        assert item.display_name == "Seller"
        assert item.blacklisted is True
        assert item.blacklist_reason == "pawn shop"
        assert item.filtered_listing_count == 1
    finally:
        connection.close()


def _policy(**overrides: object) -> SellerIntelligencePolicy:
    values: dict[str, object] = {
        "enabled": True,
        "auto_ignore_enabled": True,
        "likely_commercial_score_threshold": 70,
        "auto_ignore_score_threshold": 90,
        "auto_ignore_confidence_threshold": 0.8,
        "minimum_observations": 8,
        "active_listing_threshold": 12,
        "laptop_listing_threshold": 8,
        "repeated_content_threshold": 4,
        "model_variety_threshold": 8,
        "frequency_threshold": 12,
        "active_listing_weight": 20,
        "laptop_listing_weight": 25,
        "repeated_content_weight": 20,
        "model_variety_weight": 15,
        "frequency_weight": 10,
        "commercial_indicator_weight": 15,
        "commercial_indicators": ("магазин",),
    }
    values.update(overrides)
    return SellerIntelligencePolicy(**values)  # type: ignore[arg-type]


def _seller_listing(listing_id: str, identity: SellerIdentity | None) -> SellerListingInput:
    return SellerListingInput(listing_id, "Магазин ноутбуков", "в наличии", "Almaty", identity)


def _record_listing(repository: SQLiteListingRepository, listing_id: str) -> None:
    repository.record_observation(
        ListingObservation(
            listing_id=listing_id,
            source_url=f"https://www.olx.kz/d/obyavlenie/x-ID{listing_id}.html",
            title="Laptop",
            description=None,
            price_minor=100_000,
            currency_code="KZT",
            location_text=None,
            published_at_text=None,
            photo_urls=(),
            observed_at=NOW,
        )
    )
