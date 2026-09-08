from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.domain.notifications import NotificationIntent
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.domain.sellers import SellerEligibility
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deals import DealDraft, SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_dashboard_reports_only_confirmed_realized_profit(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        deals = SQLiteDealRepository(connection)
        at = datetime(2026, 8, 12, tzinfo=UTC)
        deals.create(
            DealDraft(
                model="Lenovo",
                asking_price_minor=100_000,
                purchase_price_minor=50_000,
                sale_price_minor=83_000,
                status="closed_sold",
                comment=None,
            ),
            at,
        )
        deals.create(
            DealDraft(
                model="Acer",
                asking_price_minor=35_000,
                purchase_price_minor=15_000,
                sale_price_minor=None,
                status="held",
                comment=None,
                additional_cost_minor=20_000,
            ),
            at,
        )

        statistics = SQLiteDashboardRepository(connection).statistics()

        assert statistics.deals_total == 2
        assert statistics.deals_closed_sold == 1
        assert statistics.realized_profit_minor == 33_000
    finally:
        connection.close()


def test_dashboard_counts_unknown_sellers_as_eligible_and_hides_filtered_queue(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        listings = SQLiteListingRepository(connection)
        notifications = SQLiteNotificationRepository(connection)
        at = datetime(2026, 9, 8, tzinfo=UTC)
        for listing_id, eligibility in (
            ("unknown", SellerEligibility.UNKNOWN_SELLER),
            ("filtered", SellerEligibility.FILTERED_COMMERCIAL),
        ):
            listings.record_observation(
                ListingObservation(
                    listing_id=listing_id,
                    source_url=f"https://example.invalid/{listing_id}",
                    title=listing_id,
                    description=None,
                    price_minor=None,
                    currency_code=None,
                    location_text=None,
                    published_at_text=None,
                    photo_urls=(),
                    observed_at=at,
                    eligibility_status=eligibility,
                )
            )
            notifications.enqueue(
                NotificationIntent(
                    listing_id,
                    None,
                    "hot_listing",
                    "windows",
                    f"notification:{listing_id}",
                    at,
                )
            )

        statistics = SQLiteDashboardRepository(connection).statistics()

        assert statistics.listings_eligible == 1
        assert statistics.listings_filtered == 1
        assert statistics.pending_notifications == 1
    finally:
        connection.close()
