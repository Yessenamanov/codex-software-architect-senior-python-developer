from pathlib import Path
from threading import Event, current_thread
from unittest.mock import patch

from test_deal_evaluation_persistence import ROOT, _setup

from ai_laptop_hunter.application.deal_evaluation_runtime import DealEvaluationRuntime
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_completion_follows_persistence_even_if_notification_reconciliation_fails(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "runtime-completion.sqlite3"
    connection = initialize_database(database_path)
    _setup(connection)
    completed = Event()
    callback_threads: list[str] = []

    def refreshed() -> None:
        callback_threads.append(current_thread().name)
        completed.set()

    runtime = DealEvaluationRuntime(
        database_path,
        ROOT / "resources/deal_policy.v1.json",
        ROOT / "resources/hardware_catalog.v1.json",
        ("Экибастуз",),
        on_evaluations_refreshed=refreshed,
    )
    try:
        with patch(
            "ai_laptop_hunter.application.deal_evaluation_runtime."
            "RefreshDealEvaluations.reconcile_notifications",
            side_effect=RuntimeError("controlled notification failure"),
        ):
            runtime.start()
            assert completed.wait(5)
            runtime.stop()
        assert callback_threads == ["deal-evaluation"]
        assert connection.execute("SELECT COUNT(*) FROM deal_evaluation_batches").fetchone() == (1,)
        assert connection.execute("SELECT COUNT(*) FROM deal_evaluations").fetchone()[0] > 0
    finally:
        runtime.stop()
        connection.close()


def test_failed_evaluation_does_not_emit_completion(tmp_path: Path) -> None:
    invoked = Event()
    completed = Event()

    def failed_refresh(**_kwargs: object) -> None:
        invoked.set()
        raise RuntimeError("controlled evaluation failure")

    runtime = DealEvaluationRuntime(
        tmp_path / "runtime-failure.sqlite3",
        ROOT / "resources/deal_policy.v1.json",
        ROOT / "resources/hardware_catalog.v1.json",
        ("Экибастуз",),
        on_evaluations_refreshed=completed.set,
    )
    try:
        with patch(
            "ai_laptop_hunter.application.deal_evaluation_runtime.RefreshDealEvaluations.execute",
            side_effect=failed_refresh,
        ):
            runtime.start()
            assert invoked.wait(5)
            runtime.stop()
        assert not completed.is_set()
    finally:
        runtime.stop()
