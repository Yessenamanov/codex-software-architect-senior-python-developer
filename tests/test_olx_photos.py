from concurrent.futures import CancelledError
from pathlib import Path
from types import TracebackType
from typing import Any
from urllib.request import Request

import pytest

from ai_laptop_hunter.domain.errors import ExternalServiceError
from ai_laptop_hunter.infrastructure.olx.photos import (
    OlxPhotoDownloader,
    PhotoDownloadLimits,
    UrllibPhotoFetcher,
    cleanup_stale_photo_batches,
)

PHOTO_ONE = "https://frankfurt.apollo.olxcdn.com/v1/files/one-KZ/image"
PHOTO_TWO = "https://ireland.apollo.olxcdn.com/v1/files/two-KZ/image"
LIMITS = PhotoDownloadLimits(
    max_images=3,
    max_bytes_per_image=32,
    max_total_bytes=48,
    timeout_seconds=2,
)


class _FakeFetcher:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch(self, url: str, *, max_bytes: int, timeout_seconds: float) -> tuple[bytes, str]:
        self.calls.append(url)
        if url == PHOTO_ONE:
            return b"\xff\xd8\xffjpeg", "image/jpeg"
        return b"\x89PNG\r\n\x1a\npng", "image/png"


def test_download_preserves_order_and_removes_temporary_batch(tmp_path: Path) -> None:
    fetcher = _FakeFetcher()
    downloader = OlxPhotoDownloader(tmp_path / "cache", LIMITS, fetcher)

    with downloader.download((PHOTO_ONE, PHOTO_TWO)) as paths:
        batch_directory = paths[0].parent
        assert tuple(path.name for path in paths) == ("01.jpg", "02.png")
        assert paths[0].read_bytes() == b"\xff\xd8\xffjpeg"
        assert all(path.is_file() for path in paths)
        assert fetcher.calls == [PHOTO_ONE, PHOTO_TWO]

    assert not batch_directory.exists()


def test_download_cancellation_stops_before_next_photo_and_cleans_batch(tmp_path: Path) -> None:
    fetcher = _FakeFetcher()
    downloader = OlxPhotoDownloader(
        tmp_path / "cache",
        LIMITS,
        fetcher,
        cancellation_requested=lambda: bool(fetcher.calls),
    )

    with pytest.raises(CancelledError), downloader.download((PHOTO_ONE, PHOTO_TWO)):
        pass

    assert fetcher.calls == [PHOTO_ONE]
    assert list((tmp_path / "cache").iterdir()) == []


def test_download_rejects_foreign_origin_before_fetch(tmp_path: Path) -> None:
    fetcher = _FakeFetcher()
    downloader = OlxPhotoDownloader(tmp_path / "cache", LIMITS, fetcher)

    with (
        pytest.raises(ExternalServiceError, match="outside the approved CDN"),
        downloader.download(("https://attacker.example/photo.jpg",)),
    ):
        pass

    assert fetcher.calls == []
    assert list((tmp_path / "cache").iterdir()) == []


def test_download_rejects_mismatched_image_signature_and_cleans_up(tmp_path: Path) -> None:
    class _InvalidFetcher:
        def fetch(self, url: str, *, max_bytes: int, timeout_seconds: float) -> tuple[bytes, str]:
            return b"<html>not an image</html>", "image/jpeg"

    downloader = OlxPhotoDownloader(tmp_path / "cache", LIMITS, _InvalidFetcher())

    with (
        pytest.raises(ExternalServiceError, match="does not match"),
        downloader.download((PHOTO_ONE,)),
    ):
        pass

    assert list((tmp_path / "cache").iterdir()) == []


def test_download_enforces_total_batch_limit_and_cleans_up(tmp_path: Path) -> None:
    class _LargeBatchFetcher:
        def fetch(self, url: str, *, max_bytes: int, timeout_seconds: float) -> tuple[bytes, str]:
            return b"\xff\xd8\xff" + b"x" * 27, "image/jpeg"

    downloader = OlxPhotoDownloader(tmp_path / "cache", LIMITS, _LargeBatchFetcher())

    with (
        pytest.raises(ExternalServiceError, match="total photo byte limit"),
        downloader.download((PHOTO_ONE, PHOTO_TWO)),
    ):
        pass

    assert list((tmp_path / "cache").iterdir()) == []


class _FakeResponse:
    status = 200
    headers = {"Content-Type": "image/jpeg", "Content-Length": "33"}

    def read(self, amount: int = -1) -> bytes:
        return b"\xff\xd8\xff" + b"x" * 30

    def geturl(self) -> str:
        return PHOTO_ONE

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None


class _FakeOpener:
    def open(self, request: Request, *, timeout: float) -> Any:
        return _FakeResponse()


def test_network_fetcher_rejects_declared_oversized_response() -> None:
    with pytest.raises(ExternalServiceError, match="per-image byte limit"):
        UrllibPhotoFetcher(_FakeOpener()).fetch(PHOTO_ONE, max_bytes=32, timeout_seconds=2)


def test_startup_cleanup_removes_only_abandoned_photo_batches(tmp_path: Path) -> None:
    cache = tmp_path / "photo-cache"
    stale = cache / "listing-abandoned"
    unrelated = cache / "keep-me"
    stale.mkdir(parents=True)
    unrelated.mkdir()
    (stale / "01.jpg").write_bytes(b"private temporary evidence")
    (unrelated / "note.txt").write_text("keep", encoding="utf-8")

    assert cleanup_stale_photo_batches(cache) == 1
    assert stale.exists() is False
    assert (unrelated / "note.txt").read_text(encoding="utf-8") == "keep"
