"""Main window that provides a safe operational overview and navigation."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.__about__ import __version__
from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.first_run import FirstRunService
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.personalization_health import EvaluateProspectiveShadowHealth
from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.application.source_retention import SourceRetentionService
from ai_laptop_hunter.application.telegram_setup import TelegramSetupService
from ai_laptop_hunter.infrastructure.personalization_artifacts import PersonalizationArtifactStore
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.presentation.backup_panel import BackupPanel
from ai_laptop_hunter.presentation.collector_panel import CollectorPanel
from ai_laptop_hunter.presentation.deal_calculator_panel import DealCalculatorPanel
from ai_laptop_hunter.presentation.deals_panel import DealsPanel
from ai_laptop_hunter.presentation.first_run_panel import FirstRunPanel
from ai_laptop_hunter.presentation.health_panel import HealthPanel
from ai_laptop_hunter.presentation.listings_panel import ListingsPanel
from ai_laptop_hunter.presentation.opportunities_panel import OpportunitiesPanel
from ai_laptop_hunter.presentation.personalization_panel import PersonalizationPanel
from ai_laptop_hunter.presentation.price_history_panel import PriceHistoryPanel
from ai_laptop_hunter.presentation.privacy_panel import PrivacyPanel
from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel
from ai_laptop_hunter.presentation.seller_window import SellerPanel
from ai_laptop_hunter.presentation.settings_panel import SettingsPanel


class DashboardWindow(QMainWindow):
    """The local MVP shell; collection remains intentionally manual and disabled by default."""

    hidden_to_tray = Signal()

    def __init__(
        self,
        dashboard_repository: SQLiteDashboardRepository,
        seller_repository: SQLiteSellerRepository,
        deal_repository: SQLiteDealRepository,
        listing_repository: SQLiteListingRepository,
        deal_evaluation_repository: SQLiteDealEvaluationRepository,
        rating_feedback_repository: SQLiteRatingFeedbackRepository,
        seed_deal_importer: SeedDealImporter,
        backup_service: BackupService,
        health_service: HealthService,
        settings_service: LocalSettingsService,
        first_run_service: FirstRunService,
        retention_service: SourceRetentionService,
        collector_runtime: ChromeCollectorRuntime | None = None,
        extension_setup: ChromeExtensionSetup | None = None,
        telegram_setup: TelegramSetupService | None = None,
        on_seller_eligibility_changed: Callable[[], None] | None = None,
        *,
        personalization_store: PersonalizationArtifactStore,
        personalization_health: EvaluateProspectiveShadowHealth,
        personalized_ranking_enabled: bool,
    ) -> None:
        super().__init__()
        self._dashboard_repository = dashboard_repository
        self._collector_runtime = collector_runtime
        self._first_run_service = first_run_service
        self._close_to_tray = False
        self._exit_requested = False
        self.setWindowTitle(f"AI Laptop Hunter {__version__}")
        self.resize(1280, 760)
        tabs = QTabWidget(self)
        tabs.setObjectName("contentTabs")
        tabs.setDocumentMode(True)
        tabs.tabBar().hide()
        self._tabs = tabs
        self._overview = self._create_overview()
        self._first_run = FirstRunPanel(first_run_service)
        self._first_run.navigate_requested.connect(self._navigate_to_title)
        self._sellers = SellerPanel(seller_repository, on_seller_eligibility_changed)
        self._deals = DealsPanel(deal_repository, seed_deal_importer)
        self._calculator = DealCalculatorPanel()
        self._listings = ListingsPanel(listing_repository)
        self._rating_feedback = RatingFeedbackPanel(rating_feedback_repository)
        self._personalization = PersonalizationPanel(
            personalization_store, personalization_health, settings_service,
            ranking_enabled=personalized_ranking_enabled,
        )
        self._hot = OpportunitiesPanel(
            deal_evaluation_repository,
            band="hot",
            empty_message="Горячих объявлений пока нет.",
        )
        self._potential = OpportunitiesPanel(
            deal_evaluation_repository,
            band="potential",
            empty_message="Потенциально выгодных объявлений пока нет.",
        )
        self._price_history = PriceHistoryPanel(listing_repository)
        self._backups = BackupPanel(backup_service)
        self._health = HealthPanel(health_service)
        self._privacy = PrivacyPanel(retention_service)
        self._settings = SettingsPanel(settings_service, telegram_setup)
        self._collector = (
            None
            if collector_runtime is None
            else CollectorPanel(collector_runtime, extension_setup, settings_service)
        )
        tabs.addTab(self._overview, "Обзор")
        tabs.addTab(self._first_run, "Начало работы")
        tabs.addTab(self._hot, "Горячие")
        tabs.addTab(self._potential, "Потенциальные")
        tabs.addTab(self._listings, "Объявления")
        tabs.addTab(self._rating_feedback, "Обучение рейтинга")
        tabs.addTab(self._personalization, "Персонализация")
        tabs.addTab(self._price_history, "История цен")
        tabs.addTab(self._calculator, "Оценка сделки")
        tabs.addTab(self._sellers, "Продавцы")
        tabs.addTab(self._deals, "Сделки")
        tabs.addTab(self._settings, "Настройки")
        if self._collector is not None:
            tabs.addTab(self._collector, "Сбор OLX")
        tabs.addTab(self._backups, "Резервные копии")
        tabs.addTab(self._privacy, "Конфиденциальность")
        tabs.addTab(self._health, "Диагностика")
        tabs.currentChanged.connect(self._on_tab_changed)
        self._navigation = QListWidget(self)
        self._navigation.setObjectName("navigation")
        self._navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._navigation.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        for index in range(tabs.count()):
            self._navigation.addItem(QListWidgetItem(tabs.tabText(index)))
        self._navigation.currentRowChanged.connect(self._navigate)
        self._page_title = QLabel()
        self._page_title.setObjectName("pageTitle")
        self._page_subtitle = QLabel()
        self._page_subtitle.setObjectName("pageSubtitle")
        self._page_subtitle.setWordWrap(True)
        self.setCentralWidget(self._create_shell(tabs))
        initial_index = 0 if first_run_service.is_completed() else tabs.indexOf(self._first_run)
        self._navigation.setCurrentRow(initial_index)
        self._on_tab_changed(initial_index)
        self.refresh_overview()

    def configure_close_to_tray(self, enabled: bool) -> None:
        self._close_to_tray = enabled

    def request_exit(self) -> None:
        self._exit_requested = True
        self._health.shutdown()
        self._settings.shutdown()
        if self._collector is not None:
            self._collector.shutdown()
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
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        cards = QGridLayout()
        cards.setHorizontalSpacing(14)
        cards.setVerticalSpacing(14)
        self._listing_value, self._listing_hint = self._add_stat_card(cards, 0, 0, "Объявления")
        self._deal_value, self._deal_hint = self._add_stat_card(cards, 0, 1, "Сделки")
        self._profit_value, self._profit_hint = self._add_stat_card(
            cards, 0, 2, "Подтверждённая прибыль", positive=True
        )
        self._notification_value, self._notification_hint = self._add_stat_card(
            cards, 1, 0, "Ожидают уведомления"
        )
        self._seller_value, self._seller_hint = self._add_stat_card(cards, 1, 1, "Продавцы")
        self._filter_value, self._filter_hint = self._add_stat_card(cards, 1, 2, "Фильтрация")
        for column in range(3):
            cards.setColumnStretch(column, 1)
        layout.addLayout(cards)
        banner = QFrame()
        banner.setObjectName("infoBanner")
        banner_layout = QVBoxLayout(banner)
        banner_layout.setContentsMargins(18, 14, 18, 14)
        banner_title = QLabel("Безопасный режим сбора OLX")
        banner_title.setObjectName("infoTitle")
        banner_layout.addWidget(banner_title)
        note = QLabel()
        self._collection_note = note
        note.setObjectName("mutedText")
        note.setWordWrap(True)
        banner_layout.addWidget(note)
        layout.addWidget(banner)
        refresh = QPushButton("Обновить показатели")
        refresh.setProperty("primary", True)
        refresh.clicked.connect(self.refresh_overview)
        actions = QHBoxLayout()
        actions.addWidget(refresh)
        actions.addStretch()
        layout.addLayout(actions)
        layout.addStretch()
        return page

    def _create_shell(self, tabs: QTabWidget) -> QWidget:
        shell = QWidget(self)
        shell.setObjectName("appShell")
        root = QHBoxLayout(shell)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame(shell)
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(218)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(18, 22, 18, 18)
        sidebar_layout.setSpacing(14)
        brand = QHBoxLayout()
        icon_label = QLabel()
        icon = QApplication.windowIcon()
        if not icon.isNull():
            icon_label.setPixmap(icon.pixmap(42, 42))
        icon_label.setFixedSize(46, 46)
        brand.addWidget(icon_label)
        brand_text = QVBoxLayout()
        name = QLabel("AI Laptop Hunter")
        name.setObjectName("brandName")
        caption = QLabel("Выгодные ноутбуки")
        caption.setObjectName("brandCaption")
        brand_text.addWidget(name)
        brand_text.addWidget(caption)
        brand.addLayout(brand_text)
        sidebar_layout.addLayout(brand)
        sidebar_layout.addWidget(self._navigation, 1)
        footer = QLabel(f"Локальная аналитика OLX.kz\nВерсия {__version__}")
        footer.setObjectName("sidebarFooter")
        footer.setWordWrap(True)
        sidebar_layout.addWidget(footer)
        root.addWidget(sidebar)

        content = QFrame(shell)
        content.setObjectName("contentArea")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(24, 20, 24, 20)
        content_layout.setSpacing(6)
        content_layout.addWidget(self._page_title)
        content_layout.addWidget(self._page_subtitle)
        content_layout.addSpacing(10)
        content_layout.addWidget(tabs, 1)
        root.addWidget(content, 1)
        return shell

    @staticmethod
    def _add_stat_card(
        grid: QGridLayout,
        row: int,
        column: int,
        title: str,
        *,
        positive: bool = False,
    ) -> tuple[QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("statCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(4)
        heading = QLabel(title)
        heading.setObjectName("statTitle")
        value = QLabel("—")
        value.setObjectName("statValuePositive" if positive else "statValue")
        hint = QLabel()
        hint.setObjectName("statHint")
        hint.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(value)
        layout.addWidget(hint)
        grid.addWidget(card, row, column)
        return value, hint

    def refresh_overview(self) -> None:
        enabled = (
            self._first_run_service.status().olx_mode_enabled
            if self._collector_runtime is None
            else self._collector_runtime.snapshot().enabled
        )
        self._collection_note.setText(
            (
                "Сбор OLX включён в текущем локальном режиме. "
                if enabled
                else "Сбор OLX отключён в текущем локальном режиме. "
            )
            + "Интерфейс не покупает товары и не связывается с продавцами."
        )
        stats = self._dashboard_repository.statistics()
        self._listing_value.setText(str(stats.listings_total))
        self._listing_hint.setText(f"{stats.listings_eligible} допущено к анализу")
        self._deal_value.setText(str(stats.deals_total))
        self._deal_hint.setText(f"{stats.deals_closed_sold} закрыто продажей")
        self._profit_value.setText(_money(stats.realized_profit_minor))
        self._profit_hint.setText("По завершённым сделкам")
        self._notification_value.setText(str(stats.pending_notifications))
        self._notification_hint.setText("Будут доставлены без повторов")
        self._seller_value.setText(str(stats.sellers_total))
        self._seller_hint.setText(
            f"Blacklist {stats.sellers_blacklisted} · Whitelist {stats.sellers_whitelisted}"
        )
        self._filter_value.setText(str(stats.listings_filtered))
        self._filter_hint.setText(f"Вероятно коммерческих: {stats.sellers_likely_commercial}")

    def _navigate(self, index: int) -> None:
        if 0 <= index < self._tabs.count():
            self._tabs.setCurrentIndex(index)

    def _navigate_to_title(self, title: str) -> None:
        for index in range(self._tabs.count()):
            if self._tabs.tabText(index) == title:
                self._navigate(index)
                return

    def _on_tab_changed(self, index: int) -> None:
        tabs = self._tabs
        if not 0 <= index < tabs.count():
            return
        self._navigation.blockSignals(True)
        self._navigation.setCurrentRow(index)
        self._navigation.blockSignals(False)
        title = tabs.tabText(index)
        self._page_title.setText(title)
        self._page_subtitle.setText(_PAGE_SUBTITLES.get(title, "Локальные данные и действия"))
        current = tabs.widget(index)
        if current is self._overview:
            self.refresh_overview()
        elif current is self._first_run:
            self._first_run.refresh()
        elif current is self._hot:
            self._hot.refresh()
        elif current is self._potential:
            self._potential.refresh()
        elif current is self._listings:
            self._listings.refresh()
        elif current is self._rating_feedback:
            self._rating_feedback.refresh()
        elif current is self._personalization:
            self._personalization.refresh()
        elif current is self._price_history:
            self._price_history.refresh()
        elif current is self._sellers:
            self._sellers.refresh()
        elif current is self._deals:
            self._deals.refresh()
        elif current is self._settings:
            self._settings.refresh()
        elif current is self._collector:
            if self._collector is not None:
                self._collector.refresh()
        elif current is self._backups:
            self._backups.refresh()
        elif current is self._privacy:
            self._privacy.refresh()
        elif current is self._health:
            self._health.refresh()


def _money(value: int) -> str:
    return f"{value:,} ₸".replace(",", " ")


_PAGE_SUBTITLES = {
    "Обзор": "Главные показатели и состояние локальной базы",
    "Начало работы": "Проверка локальной настройки и текущего режима OLX",
    "Горячие": "Объявления с сильной экономикой по проверяемой политике оценки сделок",
    "Потенциальные": "Выгодные варианты с неизвестными данными, требующие проверки",
    "Объявления": "Все собранные записи и причины фильтрации",
    "Обучение рейтинга": "HUMAN-метки для явного ручного обучения персонализации",
    "Персонализация": "Явный выбор локальной модели и описательные метрики по HUMAN-меткам",
    "История цен": "Проверенные изменения цены без перезаписи истории",
    "Оценка сделки": "Расчёт безопасной цены покупки, расходов и прибыли",
    "Продавцы": "Ручные решения и объяснимая фильтрация продавцов",
    "Сделки": "Фактические покупки, расходы, продажи и результат",
    "Настройки": "Поиск, персональный порядок, уведомления и подключение Telegram",
    "Сбор OLX": "Подключение Chrome, состояние и контролируемый запуск",
    "Резервные копии": "Проверенное создание и безопасное восстановление данных",
    "Конфиденциальность": "Срок хранения исходных текстов и ссылок OLX",
    "Диагностика": "Целостность базы, компоненты и рабочее состояние",
}
