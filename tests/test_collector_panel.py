from __future__ import annotations

import asyncio
import json
import os
import socket
import time
from dataclasses import replace
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
)

from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.presentation.collector_panel import CollectorPanel


def test_authenticated_chrome_enables_check_now_and_reconnects_after_runtime_restart(
    tmp_path: Path,
) -> None:
    application = QApplication.instance() or QApplication([])
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        chrome_collector=replace(
            base.chrome_collector, enabled=True, port=port, allowed_extension_ids=("a" * 32,),
        ),
    )
    initial = ChromeCollectorRuntime(settings, tmp_path)
    token = initial.pairing_code()

    async def verify(runtime: ChromeCollectorRuntime, panel: CollectorPanel) -> None:
        from websockets.asyncio.client import connect
        from websockets.typing import Origin

        deadline = time.monotonic() + 5
        while runtime.snapshot().state != "waiting" and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        assert runtime.snapshot().state == "waiting", runtime.snapshot()
        panel.refresh()
        assert not panel._run.isEnabled()
        async with connect(
            f"ws://127.0.0.1:{port}", origin=Origin(f"chrome-extension://{'a' * 32}"),
        ) as websocket:
            await websocket.send(json.dumps({
                "type": "hello", "protocol_version": "2.1", "request_id": "panel-hello",
                "extension_id": "a" * 32, "client_version": "0.2.5",
                "collector_contract_version": "summary-detail-plan-v2",
                "client_build_id": "cookie-fresh-collector-0.2.5-plan-v2",
                "capabilities": ["summary_phase", "ordered_detail_plan", "multi_page_discovery",
                                 "skippable_detail", "private_scope_verified", "separate_budgets"],
                "token": token,
            }))
            assert json.loads(await websocket.recv())["type"] == "hello_ack"
            deadline = time.monotonic() + 5
            while not runtime.snapshot().connected and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
            assert runtime.snapshot().connected
            assert runtime.snapshot().state == "ready"
            application.processEvents()
            panel.refresh()
            assert panel._run.isEnabled()
            assert "Сбор OLX включён" in panel._status.text()

        deadline = time.monotonic() + 5
        while runtime.snapshot().connected and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        assert not runtime.snapshot().connected
        panel.refresh()
        assert not panel._run.isEnabled()

    for runtime in (initial, ChromeCollectorRuntime(settings, tmp_path)):
        assert runtime.pairing_code() == token
        panel = CollectorPanel(runtime)
        runtime.start()
        try:
            asyncio.run(verify(runtime, panel))
        finally:
            panel.shutdown()
            panel.close()
            runtime.stop()


def test_collector_panel_renders_bounded_detail_progress(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(
        state="running",
        connected=True,
        phase="detail",
        completed=3,
        total=10,
        detail_count=3,
        planned_count=10,
        processed_count=3,
        target_processed_count=10,
        search_pages_scanned=2,
    )
    panel = CollectorPanel(runtime)
    try:
        progress = panel.findChild(QProgressBar)
        assert progress is not None
        assert progress.minimum() == 0
        assert progress.maximum() == 10
        assert progress.value() == 3
        assert progress.format() == "Обработано новых/изменённых: 3 из 10"
        run = next(
            button
            for button in panel.findChildren(QPushButton)
            if button.text() == "Проверить сейчас"
        )
        assert not run.isEnabled()
        cancel = next(
            button
            for button in panel.findChildren(QPushButton)
            if button.text() == "Отменить текущий сбор"
        )
        assert cancel.isEnabled()
        application.processEvents()
    finally:
        panel.close()


@pytest.mark.parametrize("changed", [0, 4])
def test_collector_panel_final_success_distinguishes_read_and_changed(
    tmp_path: Path, changed: int
) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(
        state="succeeded",
        phase="detail",
        completed=changed,
        total=10,
        detail_count=10,
        planned_count=10,
        processed_count=changed,
        target_processed_count=10,
        exhaustion_reason="target_reached",
    )
    panel = CollectorPanel(runtime)
    try:
        assert panel._progress.value() == changed
        assert panel._progress.format() == f"Обработано новых/изменённых: {changed} из 10"
        result = panel.findChild(QLabel, "collectorRunResult")
        assert result is not None
        assert result.text() == (
            f"Успешно обработано новых/изменённых: {changed} из 10 · "
            "Сбор завершён: цель достигнута"
        )
        application.processEvents()
    finally:
        panel.close()


@pytest.mark.parametrize(
    ("state", "reason", "outcome"),
    [
        (
            "succeeded", "results_exhausted",
            "доступные объявления по текущим фильтрам закончились",
        ),
        ("succeeded", "request_budget_exhausted", "достигнут лимит запросов"),
        ("succeeded", "time_budget_reached", "продолжим в следующем запуске"),
        ("failed", None, "Сбор завершился ошибкой"),
        ("cancelled", None, "Сбор отменён"),
    ],
)
def test_collector_panel_preserves_partial_reads_and_terminal_outcome(
    tmp_path: Path, state: str, reason: str | None, outcome: str
) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(
        state=state,
        phase="detail",
        completed=1,
        total=10,
        detail_count=3,
        detail_attempt_count=3,
        planned_count=10,
        processed_count=1,
        target_processed_count=10,
        search_pages_scanned=4,
        exhaustion_reason=reason,
    )
    panel = CollectorPanel(runtime)
    try:
        assert panel._progress.value() == 1
        assert panel._progress.maximum() == 10
        assert panel._progress.format() == "Обработано новых/изменённых: 1 из 10"
        target_note = panel.findChild(QLabel, "collectorTargetNote")
        assert target_note is not None
        assert "Цель" in target_note.text() and "зависит от текущих фильтров" in target_note.text()
        assert panel._pages_scanned.text() == "Просмотрено страниц выдачи: 4"
        assert panel._attempts.text() == "Попытки загрузки объявлений: 3"
        assert "Успешно обработано новых/изменённых: 1 из 10" in panel._run_result.text()
        assert outcome in panel._run_result.text()
        application.processEvents()
    finally:
        panel.close()


@pytest.mark.parametrize(
    ("state", "paused", "expected"),
    [
        ("ready", False, "Сбор OLX включён"),
        ("running", False, "Идёт проверка OLX"),
        ("failed", False, "Ошибка сбора"),
        ("cancelled", False, "Проверка отменена"),
        ("paused", True, "Сбор OLX приостановлен"),
    ],
)
def test_collector_panel_status_preserves_terminal_and_active_state(
    tmp_path: Path, state: str, paused: bool, expected: str,
) -> None:
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(state=state, paused=paused)
    panel = CollectorPanel(runtime)
    try:
        assert panel._status.text() == f"Статус: {expected}"
    finally:
        panel.close()


def test_collector_panel_read_progress_keeps_semantics_across_phases(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    panel = CollectorPanel(runtime)
    try:
        for phase, read in (("detail", 3), ("ingestion", 7), ("detail", 10)):
            runtime._replace_snapshot(
                state="running",
                phase=phase,
                completed=0,
                total=10,
                detail_count=read,
                planned_count=10,
                processed_count=read - 1,
                target_processed_count=10,
            )
            panel.refresh()
            assert panel._progress.value() == read - 1
            expected = f"Обработано новых/изменённых: {read - 1} из 10"
            assert panel._progress.format() == expected
            assert panel._run_result.text() == expected.replace(
                "Обработано", "Успешно обработано", 1
            )
        application.processEvents()
    finally:
        panel.close()


def test_collector_panel_uses_busy_progress_before_total_is_known(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(state="running", phase=None, completed=0, total=0)
    panel = CollectorPanel(runtime)
    try:
        progress = panel.findChild(QProgressBar)
        assert progress is not None
        assert progress.minimum() == 0
        assert progress.maximum() == 0
        assert progress.format() == "Подготовка запуска…"
        application.processEvents()
    finally:
        panel.close()


def test_collector_panel_exposes_guided_extension_setup(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    extension = tmp_path / "chrome-extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    chrome = tmp_path / "programs" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    launched: list[tuple[str, ...]] = []
    setup = ChromeExtensionSetup(
        extension,
        environment={"PROGRAMFILES": str(tmp_path / "programs")},
        launcher=launched.append,
    )
    panel = CollectorPanel(runtime, setup)
    try:
        open_chrome = panel.findChild(QPushButton, "openChromeExtensionsButton")
        open_folder = panel.findChild(QPushButton, "openChromeExtensionFolderButton")
        status = panel.findChild(QLabel, "chromeExtensionSetupStatus")
        assert open_chrome is not None
        assert open_folder is not None
        assert status is not None
        assert panel.findChild(QPushButton, "offlineAutomationCheckButton") is None

        open_chrome.click()
        open_folder.click()

        assert launched == [
            (str(chrome), "chrome://extensions/"),
            ("explorer.exe", str(extension.resolve())),
        ]
        assert "Папка расширения открыта" in status.text()
        application.processEvents()
    finally:
        panel.close()


def test_collector_panel_hides_internal_offline_acceptance_controls(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    panel = CollectorPanel(runtime)
    try:
        assert panel.findChild(QPushButton, "offlineAutomationCheckButton") is None
        assert panel.findChild(QProgressBar, "offlineAutomationProgress") is None
    finally:
        panel.shutdown()
        panel.close()


def test_collector_panel_can_toggle_automation_without_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    extension = tmp_path / "chrome-extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    chrome = tmp_path / "programs" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    setup = ChromeExtensionSetup(
        extension,
        environment={"PROGRAMFILES": str(tmp_path / "programs")},
        launcher=lambda _command: None,
    )
    service = LocalSettingsService(
        Path("config/default.toml"),
        tmp_path / "config" / "local.toml",
        tmp_path,
    )
    panel = CollectorPanel(runtime, setup, service)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: pytest.fail("Automation must not ask for OLX confirmation"),
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_args, **_kwargs: None)
    try:
        toggle = panel.findChild(QPushButton, "automationToggleButton")
        assert panel.findChild(QLineEdit, "olxApprovalReference") is None
        labels = " ".join(label.text() for label in panel.findChildren(QLabel))
        assert "ответ OLX" not in labels
        assert "письмен" not in labels
        assert "AI Laptop Hunter" not in labels
        assert "Папка расширения:" not in labels
        assert panel.findChild(QPushButton, "copyPairingCodeButton") is not None
        assert toggle is not None
        assert service.current_automation().enabled
        toggle.click()
        assert not service.current_automation().enabled

        toggle.click()
        application.processEvents()

        assert service.current_automation().enabled is True
        assert toggle.text() == "Выключить автоматизацию"

        toggle.click()
        application.processEvents()

        state = service.current_automation()
        assert state.enabled is False
        assert toggle.text() == "Включить автоматизацию"
    finally:
        panel.shutdown()
        panel.close()


def test_collector_panel_hides_technical_error_and_unknown_state(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(state="unknown_state", error="Collector run city is missing")
    panel = CollectorPanel(runtime)
    try:
        assert "unknown_state" not in panel._status.text()
        assert "Collector run city is missing" not in panel._error.text()
        assert "Причина:" in panel._error.text()
        application.processEvents()
    finally:
        panel.shutdown()
        panel.close()


def test_collector_target_and_delay_controls_use_new_user_semantics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = QApplication.instance() or QApplication([])
    service = LocalSettingsService(Path("config/default.toml"), tmp_path / "local.toml", tmp_path)
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    panel = CollectorPanel(runtime, settings_service=service)
    try:
        assert (panel._maximum_details.minimum(), panel._maximum_details.maximum()) == (10, 100)
        assert (panel._minimum_delay.minimum(), panel._minimum_delay.maximum()) == (3, 300)
        assert panel._minimum_delay.value() == 3
        panel._maximum_details.setValue(50)
        assert panel._maximum_details.value() == 50
        monkeypatch.setattr(QMessageBox, "information", lambda *_args, **_kwargs: None)
        save = panel.findChild(QPushButton, "saveCollectorParameters")
        assert save is not None
        save.click()
        assert service.current_automation().max_detail_pages == 50
        assert service.current_automation().minimum_delay_seconds == 3
        assert service.current_automation().enabled
        labels = " ".join(label.text() for label in panel.findChildren(QLabel))
        assert "Новых/изменённых за запуск" in labels
        assert "Пауза между объявлениями" in labels
        application.processEvents()
    finally:
        panel.shutdown()
        panel.close()
