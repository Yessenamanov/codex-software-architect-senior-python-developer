from datetime import timedelta
from threading import Event

from ai_laptop_hunter.application.scheduler import SearchScheduler


def test_scheduler_runs_on_request_and_stops_cleanly() -> None:
    ran = Event()
    errors: list[Exception] = []
    scheduler = SearchScheduler(
        timedelta(seconds=30),
        run_callback=ran.set,
        error_callback=errors.append,
    )

    scheduler.start()
    scheduler.request_run_now()

    assert ran.wait(timeout=1)
    scheduler.stop(timeout=1)
    assert errors == []


def test_scheduler_sends_callback_errors_to_error_handler() -> None:
    observed_error = Event()

    def raise_error() -> None:
        raise RuntimeError("expected")

    scheduler = SearchScheduler(
        timedelta(seconds=30),
        run_callback=raise_error,
        error_callback=lambda error: observed_error.set(),
    )

    scheduler.start()
    scheduler.request_run_now()

    assert observed_error.wait(timeout=1)
    scheduler.stop(timeout=1)
