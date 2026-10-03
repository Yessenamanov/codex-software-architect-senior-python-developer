"""Thread-confined startup and collector-triggered deal evaluation refresh."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Lock, Thread

from ai_laptop_hunter.application.deal_evaluation_refresh import RefreshDealEvaluations
from ai_laptop_hunter.application.shadow_personalization import ObserveShadowPersonalization
from ai_laptop_hunter.domain.geography import normalize_city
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

LOGGER = logging.getLogger(__name__)


class DealEvaluationRuntime:
    def __init__(
        self,
        database_path: Path,
        policy_path: Path,
        catalog_path: Path,
        enabled_cities: tuple[str, ...],
        seller_confidence_threshold: float | None = None,
        on_notifications_created: Callable[[], None] | None = None,
        application_data: Path | None = None,
        on_evaluations_refreshed: Callable[[], None] | None = None,
    ) -> None:
        self._database_path = database_path
        self._policy_path = policy_path
        self._catalog_path = catalog_path
        self._seller_confidence_threshold = seller_confidence_threshold
        self._on_notifications_created = on_notifications_created
        self._application_data = application_data
        self._on_evaluations_refreshed = on_evaluations_refreshed
        self._cities = tuple(
            sorted({normalize_city(city) for city in enabled_cities if normalize_city(city)})
        )
        self._lock = Lock()
        self._wake = Event()
        self._stop = Event()
        self._thread: Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._wake.set()  # Evaluate existing detail records on application startup.
        self._thread = Thread(target=self._run, name="deal-evaluation", daemon=True)
        self._thread.start()

    def request_run(self) -> None:
        self._wake.set()

    def update_cities(self, cities: tuple[str, ...]) -> None:
        normalized = tuple(
            sorted({normalize_city(city) for city in cities if normalize_city(city)})
        )
        with self._lock:
            self._cities = normalized
        self.request_run()

    def stop(self, timeout: float = 30) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if not self._thread.is_alive():
                self._thread = None

    def _run(self) -> None:
        connection: sqlite3.Connection | None = None
        try:
            connection = initialize_database(self._database_path)
            refresh = RefreshDealEvaluations(
                SQLiteDealEvaluationRepository(connection),
                SQLiteMarketSummaryRepository(connection),
                self._policy_path,
                self._catalog_path,
                self._seller_confidence_threshold,
            )
            shadow = (
                ObserveShadowPersonalization(
                    PersonalizationArtifactStore(self._application_data),
                    SQLiteShadowPredictionRepository(connection),
                )
                if self._application_data is not None else None
            )
            while not self._stop.is_set():
                self._wake.wait()
                self._wake.clear()
                if self._stop.is_set():
                    break
                with self._lock:
                    cities = self._cities
                try:
                    refresh.execute(enabled_cities=cities, as_of=datetime.now(UTC))
                except Exception:
                    LOGGER.exception("Deal evaluation refresh failed; prior history remains valid")
                    continue
                if self._on_evaluations_refreshed is not None:
                    try:
                        self._on_evaluations_refreshed()
                    except Exception:
                        LOGGER.exception("Deal evaluation completion callback failed")
                try:
                    if (
                        refresh.reconcile_notifications(datetime.now(UTC))
                        and self._on_notifications_created is not None
                    ):
                        self._on_notifications_created()
                except Exception:
                    LOGGER.exception("Deal notification reconciliation failed")
                # Deterministic persistence/notifications finish first. No shadow result
                # is returned to refresh, ordering, collection, or notification consumers.
                if shadow is not None:
                    try:
                        shadow.execute(as_of=datetime.now(UTC))
                    except Exception:
                        LOGGER.exception("Shadow observer failed; deterministic Hunter unchanged")
        except Exception:
            LOGGER.exception("Deal evaluation worker could not start")
        finally:
            if connection is not None:
                connection.close()
