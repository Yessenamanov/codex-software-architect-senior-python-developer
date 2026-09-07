"""Exercise SQLite at release scale and prove crash-safe transaction recovery."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listings", type=int, default=100_000)
    parser.add_argument("--batch-size", type=int, default=1_000)
    parser.add_argument("--work-root", type=Path, default=Path("build"))
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--crash-worker", nargs=2, metavar=("DATABASE", "MARKER"))
    values = parser.parse_args(arguments)
    if values.crash_worker:
        return _crash_worker(Path(values.crash_worker[0]), Path(values.crash_worker[1]))
    if values.listings < 1:
        parser.error("--listings must be positive")
    if not 1 <= values.batch_size <= 10_000:
        parser.error("--batch-size must be within 1..10000")
    return _run_acceptance(values.listings, values.batch_size, values.work_root, values.keep)


def _run_acceptance(listing_count: int, batch_size: int, work_root: Path, keep: bool) -> int:
    run_root = work_root.resolve() / f"sqlite-load-{uuid4().hex}"
    database = run_root / "ai_laptop_hunter.sqlite3"
    marker = run_root / "uncommitted-write.marker"
    run_root.mkdir(parents=True)
    connection = initialize_database(database)
    connection.close()

    _interrupt_uncommitted_write(database, marker)
    connection = initialize_database(database)
    repository = SQLiteListingRepository(connection)
    started = time.perf_counter()
    try:
        _verify_integrity(connection)
        if _count(connection, "advertisements") != 0:
            raise RuntimeError("Interrupted transaction leaked an uncommitted listing")

        for start in range(0, listing_count, batch_size):
            stop = min(start + batch_size, listing_count)
            results = repository.record_observations(
                tuple(_observation(index) for index in range(start, stop))
            )
            if not all(item.is_new_listing and item.created_snapshot for item in results):
                raise RuntimeError(f"Initial batch {start}:{stop} was not fully created")
        ingest_seconds = time.perf_counter() - started

        replay_count = min(batch_size, listing_count)
        replayed = repository.record_observations(
            tuple(_observation(index) for index in range(replay_count))
        )
        if any(item.created_snapshot or item.price_changed for item in replayed):
            raise RuntimeError("Unchanged replay created duplicate history")

        changed = repository.record_observations(
            tuple(_observation(index, price_delta=-5_000) for index in range(replay_count))
        )
        if not all(item.created_snapshot and item.price_changed for item in changed):
            raise RuntimeError("Changed-price batch did not create complete history")

        projection_started = time.perf_counter()
        projection = repository.list_current("all")
        projection_seconds = time.perf_counter() - projection_started
        counts = {
            "advertisements": _count(connection, "advertisements"),
            "listing_snapshots": _count(connection, "listing_snapshots"),
            "price_history": _count(connection, "price_history"),
        }
        expected_counts = {
            "advertisements": listing_count,
            "listing_snapshots": listing_count + replay_count,
            "price_history": replay_count,
        }
        if counts != expected_counts:
            raise RuntimeError(f"Unexpected durable counts: {counts}, expected {expected_counts}")
        if len(projection) != listing_count:
            raise RuntimeError("Current-listing projection returned an incomplete result")
        _verify_integrity(connection)
    finally:
        connection.close()

    report = {
        "status": "passed",
        "listings": listing_count,
        "batch_size": batch_size,
        "interrupted_transaction_rolled_back": True,
        "ingest_seconds": round(ingest_seconds, 3),
        "full_projection_seconds": round(projection_seconds, 3),
        "database_bytes": database.stat().st_size,
        **counts,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    if not keep:
        shutil.rmtree(run_root)
    else:
        print(f"Retained acceptance database: {database}")
    return 0


def _interrupt_uncommitted_write(database: Path, marker: Path) -> None:
    process = subprocess.Popen(  # noqa: S603 - fixed Python executable and local script
        [sys.executable, __file__, "--crash-worker", str(database), str(marker)]
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and not marker.is_file():
        if process.poll() is not None:
            raise RuntimeError(f"Crash worker exited early with code {process.returncode}")
        time.sleep(0.02)
    if not marker.is_file():
        process.kill()
        process.wait(timeout=5)
        raise RuntimeError("Crash worker did not reach its uncommitted transaction")
    process.kill()
    process.wait(timeout=5)


def _crash_worker(database: Path, marker: Path) -> int:
    connection = initialize_database(database)
    connection.execute("BEGIN IMMEDIATE")
    connection.execute(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, first_seen_at, last_seen_at, status
        ) VALUES (?, ?, ?, ?, ?, 'active')
        """,
        (
            "interrupted-probe",
            "https://www.olx.kz/d/obyavlenie/interrupted-IDprobe.html",
            "Interrupted transaction probe",
            "2026-09-07T00:00:00+00:00",
            "2026-09-07T00:00:00+00:00",
        ),
    )
    marker.write_text("uncommitted", encoding="utf-8")
    time.sleep(300)
    return 3


def _observation(index: int, price_delta: int = 0) -> ListingObservation:
    listing_id = f"load-{index:08d}"
    return ListingObservation(
        listing_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/load-ID{listing_id}.html",
        title=f"Synthetic laptop {index}",
        description="Synthetic release-scale acceptance record",
        price_minor=100_000 + (index % 500) * 100 + price_delta,
        currency_code="KZT",
        location_text="Acceptance city",
        published_at_text="Acceptance fixture",
        photo_urls=(),
        observed_at=datetime(2026, 9, 7, 12, 0, tzinfo=UTC),
    )


def _verify_integrity(connection: sqlite3.Connection) -> None:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()
    foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
    if integrity != ("ok",) or foreign_keys:
        raise RuntimeError(
            f"SQLite verification failed: integrity={integrity}, foreign_keys={foreign_keys[:5]}"
        )


def _count(connection: sqlite3.Connection, table: str) -> int:
    allowed = {"advertisements", "listing_snapshots", "price_history"}
    if table not in allowed:
        raise ValueError(f"Unsupported count table: {table}")
    row = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    if row is None:
        raise RuntimeError(f"SQLite did not return a count for {table}")
    return int(row[0])


if __name__ == "__main__":
    raise SystemExit(main())
