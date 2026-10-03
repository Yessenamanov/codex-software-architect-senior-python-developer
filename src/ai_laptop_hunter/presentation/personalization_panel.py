"""Local descriptive model state and explicit existing artifact lifecycle actions."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.personalization_health import EvaluateProspectiveShadowHealth
from ai_laptop_hunter.application.personalization_metrics import PersonalizationMetrics
from ai_laptop_hunter.domain.errors import ApplicationError
from ai_laptop_hunter.infrastructure.personalization_artifacts import (
    PersonalizationArtifactStore,
    PersonalizationStoreError,
)
from ai_laptop_hunter.presentation.display import deal_band_label, format_datetime


class PersonalizationPanel(QWidget):
    def __init__(
        self,
        store: PersonalizationArtifactStore,
        health: EvaluateProspectiveShadowHealth,
        settings: LocalSettingsService,
        *,
        ranking_enabled: bool,
    ) -> None:
        super().__init__()
        self._store = store
        self._health = health
        self._settings = settings
        self._ranking_enabled = ranking_enabled
        self._selection_valid = False
        self._selected_id: str | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        self._selection_text = self._label(layout, "personalizationSelection")
        self._ranking_text = self._label(layout, "personalizationRanking")
        self._training_text = self._label(layout, "personalizationTraining")
        self._holdout_text = self._label(layout, "personalizationHoldout")
        self._health_text = self._label(layout, "personalizationHealth")
        self._artifacts = QComboBox()
        self._artifacts.setObjectName("personalizationArtifacts")
        self._artifacts.currentIndexChanged.connect(self._candidate_changed)
        layout.addWidget(QLabel("Сохранённые модели"))
        layout.addWidget(self._artifacts)
        self._candidate_text = self._label(layout, "personalizationCandidate")
        actions = QHBoxLayout()
        self._select = QPushButton("Выбрать модель")
        self._select.setObjectName("personalizationSelect")
        self._select.clicked.connect(self._select_artifact)
        self._rollback = QPushButton("Вернуть предыдущий выбор")
        self._rollback.setObjectName("personalizationRollback")
        self._rollback.clicked.connect(self._rollback_selection)
        refresh = QPushButton("Обновить")
        refresh.setObjectName("personalizationRefresh")
        refresh.clicked.connect(self.refresh)
        for button in (self._select, self._rollback, refresh):
            actions.addWidget(button)
        layout.addLayout(actions)
        self._status = self._label(layout, "personalizationStatus")
        note = self._label(layout, "personalizationNote")
        note.setText(
            "Показатели описывают сохранённые оценки и не гарантируют качество. "
            "Выбор и откат выполняются только по вашему действию, без удаления моделей. "
            "Персональный порядок включается отдельно в Настройках. "
            "Обучение запускается вручную из исходников приложения."
        )
        layout.addStretch()
        scroll.setWidget(page)
        root.addWidget(scroll)
        self.refresh()

    @staticmethod
    def _label(layout: QVBoxLayout, name: str) -> QLabel:
        label = QLabel()
        label.setObjectName(name)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    def refresh(self) -> None:
        self._status.clear()
        self._selection_valid = False
        self._selected_id = None
        self._select.setEnabled(False)
        self._rollback.setEnabled(False)
        self._rollback.setToolTip("Предыдущего выбора нет либо история недоступна.")
        self._training_text.setText("Обучение: модель не выбрана.")
        self._holdout_text.setText("Проверка на отложенных оценках: модель не выбрана.")
        self._health_text.setText("Проверка на новых оценках: модель не выбрана.")
        self._ranking_text.setText(
            "Персональный порядок в текущем запуске: "
            + ("включён" if self._ranking_enabled else "выключен")
        )
        try:
            saved = self._settings.current_personalization().ranking_enabled
        except (ApplicationError, OSError):
            self._ranking_text.setText(self._ranking_text.text() + ". Настройка недоступна.")
        else:
            self._ranking_text.setText(
                self._ranking_text.text()
                + ". Сохранено для запуска: "
                + ("включён" if saved else "выключен")
                + (". Требуется перезапуск." if saved != self._ranking_enabled else ".")
            )
        self._artifacts.blockSignals(True)
        self._artifacts.clear()
        self._artifacts.addItem("Выберите сохранённую модель", None)
        try:
            ids = self._store.list_ids()
        except (OSError, PersonalizationStoreError):
            self._candidate_text.setText("Список сохранённых моделей недоступен.")
        else:
            for artifact_id in ids:
                self._artifacts.addItem(artifact_id[:12], artifact_id)
                self._artifacts.setItemData(
                    self._artifacts.count() - 1, artifact_id, role=Qt.ItemDataRole.ToolTipRole
                )
            self._candidate_text.setText(
                f"Сохранённых моделей: {len(ids)}." if ids else "Сохранённых моделей пока нет."
            )
        self._artifacts.blockSignals(False)
        try:
            selection = self._store.selection(check_prediction=False)
            self._selection_valid = True
            self._selected_id = selection.selected_artifact_id
            self._rollback.setEnabled(bool(selection.history))
            self._rollback.setToolTip(
                "Восстановить предыдущий выбор без удаления моделей."
                if selection.history else "Предыдущего выбора нет."
            )
            if self._selected_id is None:
                self._selection_text.setText("Выбранная модель: не выбрана.")
                self._selection_text.setToolTip("")
                return
            artifact = self._store.load(self._selected_id, check_prediction=False)
            self._selection_text.setText(f"Выбранная модель: {artifact.artifact_id[:12]}")
            self._selection_text.setToolTip(artifact.artifact_id)
            metadata = artifact.training_metadata
            counts = metadata.train_class_counts
            self._training_text.setText(
                f"Оценок для обучения: {metadata.train_count} · "
                f"Для проверки: {metadata.holdout_count}\n"
                "Данных для персонализации: "
                + {
                    "technical_only": "пока мало",
                    "initial_calibration": "достаточно для начальной персонализации",
                    "meaningful_personalization": "достаточно для более надёжной персонализации",
                }.get(artifact.readiness.value, "готовность не определена")
                + " (ориентир, не оценка качества)\n"
                + f"Граница обучающих данных: {format_datetime(metadata.split_cutoff)}\n"
                + f"Ваши оценки: {deal_band_label('hot')} {counts.hot}, "
                + f"{deal_band_label('potential')} {counts.potential}, "
                + f"{deal_band_label('ordinary')} {counts.ordinary}, "
                + f"{deal_band_label('bad')} {counts.bad}"
            )
            self._holdout_text.setText(
                "Проверка на отложенных оценках\n" + _metrics_text(artifact.holdout_metrics)
            )
        except (PersonalizationStoreError, OSError, ValueError, RecursionError):
            self._selection_valid = False
            self._select.setEnabled(False)
            self._rollback.setEnabled(False)
            self._selection_text.setText(
                "Выбор модели недоступен: сохранённые данные повреждены, "
                "отсутствуют либо несовместимы. Автоматическое исправление не выполняется."
            )
            self._selection_text.setToolTip("")
            return
        try:
            report = self._health.execute(
                artifact_id=artifact.artifact_id, cutoff=datetime.now(UTC)
            )
            self._health_text.setText(
                f"Проверка на новых оценках · {format_datetime(report.cutoff)}\n"
                f"Пригодных оценок: {report.usable_labelled_count}\n"
                + _metrics_text(report.metrics)
            )
        except (ApplicationError, sqlite3.Error, OSError, ValueError):
            self._health_text.setText("Проверка на новых оценках: данные недоступны.")

    def _candidate_changed(self) -> None:
        artifact_id = self._artifacts.currentData()
        self._select.setEnabled(False)
        if not isinstance(artifact_id, str):
            return
        try:
            self._store.load(artifact_id, check_prediction=False)
        except (PersonalizationStoreError, OSError, RecursionError):
            self._candidate_text.setText("Данные модели отсутствуют, повреждены или несовместимы.")
            return
        self._candidate_text.setText(f"Модель: {artifact_id[:12]}")
        self._select.setEnabled(self._selection_valid and artifact_id != self._selected_id)

    def _select_artifact(self) -> None:
        artifact_id = self._artifacts.currentData()
        if not isinstance(artifact_id, str) or not self._select.isEnabled():
            return
        try:
            self._store.select(artifact_id)
        except (PersonalizationStoreError, OSError, RecursionError):
            message = "Модель не выбрана: сохранённые данные недоступны. Обновите список моделей."
        else:
            message = "Модель выбрана явно. Настройка персонального порядка не изменена."
        self.refresh()
        self._status.setText(message)

    def _rollback_selection(self) -> None:
        if not self._rollback.isEnabled():
            return
        try:
            self._store.rollback()
        except (PersonalizationStoreError, OSError, RecursionError):
            message = "Откат не выполнен: предыдущий выбор недоступен."
        else:
            message = "Предыдущий выбор восстановлен. Модели сохранены."
        self.refresh()
        self._status.setText(message)


def _metrics_text(metrics: PersonalizationMetrics | None) -> str:
    if metrics is None:
        return "Недостаточно данных: пока нет пригодных оценок для проверки."
    return (
        f"Оценок: {metrics.example_count} · Доля совпадений: {metrics.accuracy:.3f}\n"
        f"Средняя точность по категориям: {metrics.balanced_accuracy:.3f} · "
        f"Средний F1 по категориям: {metrics.macro_f1:.3f}\n"
        f"Среднее расхождение в категориях: {metrics.mean_absolute_ordinal_distance:.3f}\n"
        f"Противоположных оценок: {metrics.catastrophic_disagreement_count} "
        f"(доля {metrics.catastrophic_disagreement_rate:.3f})"
    )
