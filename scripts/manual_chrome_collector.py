"""Run one visible Chrome collector diagnostic against the local database."""

from __future__ import annotations

import argparse
import asyncio
import sqlite3
from dataclasses import replace

from ai_laptop_hunter.application.collector_run import CollectorRunCoordinator
from ai_laptop_hunter.application.collector_service import ChromeCollectorRunService
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.config.runtime_paths import resolve_runtime_paths
from ai_laptop_hunter.infrastructure.collector.loopback import ChromeCollectorLoopbackServer
from ai_laptop_hunter.infrastructure.collector.pairing import PairingTokenStore
from ai_laptop_hunter.infrastructure.collector.protocol import (
    ClientMessage,
    SearchDefinition,
    ServerMessage,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def main() -> int:
    arguments = _arguments()
    return asyncio.run(_run(arguments))


async def _run(arguments: argparse.Namespace) -> int:
    runtime = resolve_runtime_paths()
    loaded = load_settings(
        runtime.default_config,
        runtime.local_config,
        runtime.application_data,
    )
    collector_settings = replace(
        loaded.chrome_collector,
        enabled=True,
        allowed_extension_ids=(arguments.extension_id,),
    )
    connection: sqlite3.Connection | None = None
    service: ChromeCollectorRunService | None = None
    try:
        connection = initialize_database(loaded.storage.database_path)
        repository = SQLiteListingRepository(connection)
        coordinator = CollectorRunCoordinator(repository, IngestOlxListing(repository))

        async def handle(message: ClientMessage) -> ServerMessage | None:
            return coordinator.handle(message)

        pairing = PairingTokenStore(runtime.application_data / "collector" / "pairing.json")
        server = ChromeCollectorLoopbackServer(collector_settings, pairing, handle)
        service = ChromeCollectorRunService(server, coordinator)
        await service.start()
        print(f"Extension ID: {arguments.extension_id}")
        print(f"Pairing code: {pairing.load_or_create().get_secret_value()}")
        print("Waiting for the AI Laptop Hunter Chrome extension...")
        await service.wait_for_extension(arguments.connection_timeout)
        print("Connected. The controlled OLX tabs will be visible.")
        snapshot = await service.run_once(
            tuple(arguments.search),
            run_timeout_seconds=arguments.run_timeout,
            max_detail_pages=arguments.max_detail_pages,
            navigation_timeout_ms=arguments.navigation_timeout_ms,
            minimum_delay_ms=arguments.minimum_delay_ms,
        )
        print(
            f"Run state={snapshot.state}, phase={snapshot.phase}, "
            f"progress={snapshot.completed}/{snapshot.total}"
        )
        if snapshot.error_code is not None:
            print(f"Error {snapshot.error_code}: {snapshot.error_detail}")
            return 2
        return 0
    finally:
        if service is not None:
            await service.stop()
        if connection is not None:
            connection.close()


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extension-id", required=True, type=_extension_id)
    parser.add_argument(
        "--search",
        required=True,
        action="append",
        type=_search_definition,
        metavar="ID=HTTPS_OLX_URL",
    )
    parser.add_argument("--connection-timeout", type=int, default=120)
    parser.add_argument("--run-timeout", type=int, default=300)
    parser.add_argument("--max-detail-pages", type=int, default=25)
    parser.add_argument("--navigation-timeout-ms", type=int, default=30_000)
    parser.add_argument("--minimum-delay-ms", type=int, default=2_000)
    return parser.parse_args()


def _extension_id(value: str) -> str:
    if len(value) != 32 or any(character not in "abcdefghijklmnop" for character in value):
        raise argparse.ArgumentTypeError("extension ID must contain 32 letters from a to p")
    return value


def _search_definition(value: str) -> SearchDefinition:
    search_id, separator, url = value.partition("=")
    if not separator or not search_id or not url:
        raise argparse.ArgumentTypeError("search must use ID=HTTPS_OLX_URL")
    try:
        return SearchDefinition(search_id=search_id, url=url)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


if __name__ == "__main__":
    raise SystemExit(main())
