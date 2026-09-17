"""Run a packaged Windows application against isolated legacy and per-user data."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

from ai_laptop_hunter.infrastructure.migrations.runner import known_migration_versions
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def main(arguments: list[str] | None = None) -> int:
    values = sys.argv[1:] if arguments is None else arguments
    if len(values) != 4:
        print(
            "Usage: smoke_windows_distribution.py "
            "<distribution> <work-root> <expected-git-sha> <expected-version>"
        )
        return 2
    distribution = Path(values[0]).resolve()
    expected_git_sha = values[2]
    expected_version = values[3]
    work_root = Path(values[1]).resolve() / f"packaged-smoke-{uuid4().hex}"
    executable = distribution / "AI Laptop Hunter.exe"
    if not executable.is_file():
        print(f"Missing executable: {executable}")
        return 2

    work_root.mkdir(parents=True, exist_ok=True)
    _verify_build_info(
        executable,
        work_root / "build-info.json",
        expected_git_sha,
        expected_version,
    )

    legacy_working = work_root / "legacy-working"
    source_database = legacy_working / "data" / "ai_laptop_hunter.sqlite3"
    isolated_local = work_root / "local-app-data"
    _prepare_legacy_database(source_database)
    source_hash = _sha256(source_database)
    environment = dict(os.environ)
    environment["LOCALAPPDATA"] = str(isolated_local)
    process = subprocess.Popen(  # noqa: S603 - fixed verified executable, no shell
        [str(executable)],
        cwd=legacy_working,
        env=environment,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        target = isolated_local / "AI Laptop Hunter" / "data" / "ai_laptop_hunter.sqlite3"
        log_path = isolated_local / "AI Laptop Hunter" / "logs" / "application.log"
        _wait_for_startup(process, target, log_path, timeout_seconds=60)
        _verify_imported_database(target)
    finally:
        _stop_process(process)

    if source_hash != _sha256(source_database):
        raise RuntimeError("Packaged application modified the legacy source database")
    print(f"Packaged application smoke test passed: {work_root}")
    return 0


def _verify_build_info(
    executable: Path,
    output: Path,
    expected_git_sha: str,
    expected_version: str,
) -> None:
    result = subprocess.run(  # noqa: S603 - fixed verified executable, no shell
        [str(executable), "--build-info", str(output)],
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Packaged build identity exited with code {result.returncode}")
    try:
        payload = json.loads(output.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise RuntimeError("Packaged build identity output is invalid") from error
    if payload.get("git_sha") != expected_git_sha:
        raise RuntimeError("Packaged executable Git SHA does not match expected Git HEAD")
    if payload.get("short_git_sha") != expected_git_sha[:12]:
        raise RuntimeError("Packaged executable short Git SHA is invalid")
    if payload.get("app_version") != expected_version:
        raise RuntimeError("Packaged executable version does not match expected version")


def _prepare_legacy_database(path: Path) -> None:
    connection = initialize_database(path)
    try:
        connection.execute(
            "INSERT INTO settings(key, value_json, updated_at) VALUES (?, ?, ?)",
            ("packaged_legacy_smoke", "{}", "now"),
        )
        connection.commit()
    finally:
        connection.close()


def _wait_for_startup(
    process: subprocess.Popen[bytes],
    database_path: Path,
    log_path: Path,
    timeout_seconds: int,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        exit_code = process.poll()
        if exit_code is not None:
            raise RuntimeError(f"Packaged application exited early with code {exit_code}")
        log_text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
        if (
            database_path.is_file()
            and database_path.stat().st_size > 0
            and "Telegram credential vault is available" in log_text
        ):
            return
        time.sleep(0.1)
    log_tail = _read_log_tail(log_path)
    raise RuntimeError(
        "Packaged application did not initialize its database and Telegram vault "
        f"within {timeout_seconds}s. Application log tail:\n{log_tail}"
    )


def _read_log_tail(path: Path, *, max_characters: int = 8000) -> str:
    if not path.is_file():
        return "<application.log was not created>"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        return f"<cannot read application.log: {error}>"
    if not text:
        return "<application.log is empty>"
    return text[-max_characters:]


def _verify_imported_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        marker = connection.execute(
            "SELECT COUNT(*) FROM settings WHERE key = 'packaged_legacy_smoke'"
        ).fetchone()
        migrations = connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
    finally:
        connection.close()
    if integrity != ("ok",):
        raise RuntimeError(f"Packaged database failed integrity check: {integrity}")
    if marker != (1,):
        raise RuntimeError("Packaged application did not import legacy data")
    if migrations != (len(known_migration_versions()),):
        raise RuntimeError("Packaged application database has an incomplete migration state")


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
