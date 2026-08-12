"""Main window that provides a safe operational overview and navigation."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QLabel, QMainWindow, QPushButton, QTabWidget, QVBoxLayout, QWidget

from ai_laptop_hunter.__about__ import __version__
from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.presentation.deals_panel import DealsPanel
from ai_laptop_hunter.presentation.deal_calculator_panel import DealCalculatorPanel
from ai_laptop_hunter.presentation.backup_panel import BackupPanel
from ai_laptop_hunter.presentation.health_panel import HealthPanel
from ai_laptop_hunter.presentation.listings_panel import ListingsPanel
from ai_laptop_hunter.presentation.seller_window import SellerPanel


class DashboardWindow(QMainWindow):
    """The local MVP shell; collection remains intentionally manual and disabled by default."""

    hidden_to_tray = Signal()

    def __init__(
        self,
        dashboard_repository: SQLiteDashboardRepository,
        seller_repository: SQLiteSellerRepository,
        deal_repository: SQLiteDealRepository,
        listing_repository: SQLiteListingRepository,
        seed_deal_importer: SeedDealImporter,
        backup_service: BackupService,
        health_service: HealthService,
    ) -> None:
        super().__init__()
        self._dashboard_repository = dashboard_repository
        self._close_to_tray = False
        self._exit_requested = False
        self.setWindowTitle(f"AI Laptop Hunter {__version__}")
        self.resize(1180, 720)
        tabs = QTabWidget(self)
        self._overview = self._create_overview()
        self._sellers = SellerPanel(seller_repository)
        self._deals = DealsPanel(deal_repository, seed_deal_importer)
        self._calculator = DealCalculatorPanel()
        self._listings = ListingsPanel(listing_repository)
        self._backups = BackupPanel(backup_service)
        self._health = HealthPanel(health_service)
        tabs.addTab(self._overview, "Обзор")
        tabs.addTab(self._listings, "Объявления")
        tabs.addTab(self._calculator, "Оценка сделки")
        tabs.addTab(self._sellers, "Продавцы")
        tabs.addTab(self._deals, "Сделки")
        tabs.addTab(self._backups, "Резервные копии")
        tabs.addTab(self._health, "Диагностика")
        tabs.currentChanged.connect(self._on_tab_changed)
        self.setCentralWidget(tabs)
        self.refresh_overview()

    def configure_close_to_tray(self, enabled: bool) -> None:
        self._close_to_tray = enabled

    def request_exit(self) -> None:
        self._exit_requested = True
        self._health.shutdown()
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        if self._close_to_tray and not self._exit_requested:
            event.ignore()
            self.hide()
            self.hidden_to_tray.emit()
            return
        super().closeEvent(event)

    def _create_overview(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        title = QLabel("AI Laptop Hunter")
        title.setStyleSheet("font-size: 24px; font-weight: 600;")
        layout.addWidget(title)
        self._summary = QLabel()
        self._summary.setStyleSheet("font-size: 15px; line-height: 1.5;")
        layout.addWidget(self._summary)
        note = QLabel(
            "Автоматический сбор OLX по-прежнему отключён до подтверждения разрешённого способа и лимитов. "
            "Интерфейс не покупает товары и не связывается с продавцами."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        refresh = QPushButton("Обновить показатели")
        refresh.clicked.connect(self.refresh_overview)
        layout.addWidget(refresh)
        layout.addStretch()
        return page

    def refresh_overview(self) -> None:
        stats = self._dashboard_repository.statistics()
        self._summary.setText(
            "\n".join(
                (
                    f"Объявлений в базе: {stats.listings_total}",
                    f"Допущено к анализу: {stats.listings_eligible}",
                    f"Отфильтровано Seller Intelligence: {stats.listings_filtered}",
                    f"Продавцов: {stats.sellers_total}",
                    f"Blacklist / Whitelist: {stats.sellers_blacklisted} / {stats.sellers_whitelisted}",
                    f"Вероятно коммерческих: {stats.sellers_likely_commercial}",
                    f"Ожидающих уведомлений: {stats.pending_notifications}",
                    f"Сделок в истории / закрыто продажей: {stats.deals_total} / {stats.deals_closed_sold}",
                    f"Подтверждённая валовая прибыль: {_money(stats.realized_profit_minor)}",
                )
            )
        )

    def _on_tab_changed(self, index: int) -> None:
        if index == 0:
            self.refresh_overview()
        elif index == 1:
            self._listings.refresh()
        elif index == 3:
            self._sellers.refresh()
        elif index == 4:
            self._deals.refresh()
        elif index == 5:
            self._backups.refresh()
        elif index == 6:
            self._health.refresh()


def _money(value: int) -> str:
    return f"{value:,} ₸".replace(",", " ")
