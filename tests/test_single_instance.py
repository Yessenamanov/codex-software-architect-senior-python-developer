from pathlib import Path

from ai_laptop_hunter.infrastructure.single_instance import SingleInstanceGuard


def test_only_one_guard_can_own_application_lock(tmp_path: Path) -> None:
    first = SingleInstanceGuard(tmp_path / "application.lock")
    second = SingleInstanceGuard(tmp_path / "application.lock")

    assert first.try_acquire() is True
    assert first.try_acquire() is True
    assert second.try_acquire() is False

    first.release()
    assert second.try_acquire() is True
    second.release()
