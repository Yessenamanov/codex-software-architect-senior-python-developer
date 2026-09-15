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


def test_interval_update_reschedules_without_triggering_a_run() -> None:
    ran = Event()
    scheduler = SearchScheduler(
        timedelta(seconds=30),
        run_callback=ran.set,
        error_callback=lambda _error: None,
    )

    scheduler.start()
    scheduler.update_interval(timedelta(milliseconds=100))

    assert ran.wait(timeout=1)
    scheduler.stop(timeout=1)


def test_repeated_manual_requests_are_coalesced_while_callback_is_running() -> None:
    first_entered = Event()
    second_entered = Event()
    release_first = Event()
    calls = 0

    def run() -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            first_entered.set()
            release_first.wait(timeout=1)
        elif calls == 2:
            second_entered.set()

    scheduler = SearchScheduler(
        timedelta(seconds=30),
        run_callback=run,
        error_callback=lambda _error: None,
    )
    scheduler.start()
    scheduler.request_run_now()
    assert first_entered.wait(timeout=1)
    for _ in range(10):
        scheduler.request_run_now()
    release_first.set()
    assert second_entered.wait(timeout=1)
    scheduler.stop(timeout=1)

    assert calls == 2
