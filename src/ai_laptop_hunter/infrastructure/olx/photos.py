"""Bounded OLX photo downloads with strict origins and temporary-file cleanup."""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import CancelledError
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from types import TracebackType
from typing import IO, Protocol, Self, cast
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ai_laptop_hunter.domain.errors import ExternalServiceError
from ai_laptop_hunter.infrastructure.olx.image_urls import validated_olx_photo_url

_MEDIA_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PhotoDownloadLimits:
    """Caller-selected resource limits for one listing's temporary image batch."""

    max_images: int
    max_bytes_per_image: int
    max_total_bytes: int
    timeout_seconds: float

    def __post_init__(self) -> None:
        if not 1 <= self.max_images <= 50:
            raise ValueError("Photo count limit must be between 1 and 50")
        if self.max_bytes_per_image <= 0 or self.max_total_bytes < self.max_bytes_per_image:
            raise ValueError("Photo byte limits are invalid")
        if self.timeout_seconds <= 0:
            raise ValueError("Photo download timeout must be positive")


class PhotoFetcher(Protocol):
    """Fetch one approved URL without deciding temporary storage policy."""

    def fetch(self, url: str, *, max_bytes: int, timeout_seconds: float) -> tuple[bytes, str]: ...


class _HttpResponse(Protocol):
    status: int
    headers: Mapping[str, str]

    def read(self, amount: int = -1) -> bytes: ...

    def geturl(self) -> str: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...


class _UrlOpener(Protocol):
    def open(self, request: Request, *, timeout: float) -> _HttpResponse: ...


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message[str, str],
        newurl: str,
    ) -> Request | None:
        raise HTTPError(req.full_url, code, "OLX photo redirects are not allowed", headers, fp)


class UrllibPhotoFetcher:
    """Stream one photo through the standard library without following redirects."""

    def __init__(self, opener: _UrlOpener | None = None) -> None:
        self._opener = opener or cast(_UrlOpener, build_opener(_RejectRedirects()))

    def fetch(self, url: str, *, max_bytes: int, timeout_seconds: float) -> tuple[bytes, str]:
        try:
            approved_url = validated_olx_photo_url(url)
            request = Request(
                approved_url,
                headers={
                    "Accept": "image/jpeg,image/png,image/webp",
                    "User-Agent": "AI-Laptop-Hunter/0.1",
                },
            )
            with self._opener.open(request, timeout=timeout_seconds) as response:
                validated_olx_photo_url(response.geturl())
                if response.status != 200:
                    raise ExternalServiceError(f"OLX photo server returned HTTP {response.status}")
                media_type = (
                    response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                )
                if media_type not in _MEDIA_EXTENSIONS:
                    raise ExternalServiceError("OLX photo response has an unsupported media type")
                length_text = response.headers.get("Content-Length")
                if length_text is not None:
                    try:
                        declared_length = int(length_text)
                    except ValueError as error:
                        raise ExternalServiceError(
                            "OLX photo response has an invalid content length"
                        ) from error
                    if declared_length < 0 or declared_length > max_bytes:
                        raise ExternalServiceError("OLX photo exceeds the per-image byte limit")
                content = response.read(max_bytes + 1)
        except ExternalServiceError:
            raise
        except (HTTPError, URLError, OSError, ValueError) as error:
            raise ExternalServiceError("Unable to download an OLX photo") from error
        if len(content) > max_bytes:
            raise ExternalServiceError("OLX photo exceeds the per-image byte limit")
        return content, media_type


class OlxPhotoDownloader:
    """Materialize a bounded image batch and always delete it after the caller finishes."""

    def __init__(
        self,
        cache_directory: Path,
        limits: PhotoDownloadLimits,
        fetcher: PhotoFetcher | None = None,
        cancellation_requested: Callable[[], bool] | None = None,
    ) -> None:
        self._cache_directory = cache_directory
        self._limits = limits
        self._fetcher = fetcher or UrllibPhotoFetcher()
        self._cancellation_requested = cancellation_requested or (lambda: False)

    @contextmanager
    def download(self, urls: tuple[str, ...]) -> Iterator[tuple[Path, ...]]:
        """Yield ordered temporary image paths and remove the complete batch on exit."""
        if len(urls) > self._limits.max_images:
            raise ExternalServiceError("Listing exceeds the configured photo count limit")
        try:
            self._cache_directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ExternalServiceError("Cannot create the temporary photo cache") from error
        with TemporaryDirectory(prefix="listing-", dir=self._cache_directory) as temporary:
            directory = Path(temporary)
            paths: list[Path] = []
            total_bytes = 0
            for image_index, url in enumerate(urls, start=1):
                if self._cancellation_requested():
                    raise CancelledError
                try:
                    approved_url = validated_olx_photo_url(url)
                except ValueError as error:
                    raise ExternalServiceError(
                        "OLX photo URL is outside the approved CDN"
                    ) from error
                content, media_type = self._fetcher.fetch(
                    approved_url,
                    max_bytes=self._limits.max_bytes_per_image,
                    timeout_seconds=self._limits.timeout_seconds,
                )
                if self._cancellation_requested():
                    raise CancelledError
                extension = _validated_image_extension(content, media_type)
                total_bytes += len(content)
                if total_bytes > self._limits.max_total_bytes:
                    raise ExternalServiceError(
                        "Listing exceeds the configured total photo byte limit"
                    )
                path = directory / f"{image_index:02d}{extension}"
                try:
                    path.write_bytes(content)
                except OSError as error:
                    raise ExternalServiceError("Cannot write a temporary OLX photo") from error
                paths.append(path)
            yield tuple(paths)


def cleanup_stale_photo_batches(cache_directory: Path) -> int:
    """Remove only abandoned downloader-owned directories after an interrupted process."""
    if not cache_directory.exists():
        return 0
    try:
        root = cache_directory.resolve(strict=True)
        candidates = tuple(cache_directory.glob("listing-*"))
    except OSError as error:
        raise ExternalServiceError("Cannot inspect the temporary OLX photo cache") from error
    removed = 0
    for candidate in candidates:
        try:
            if (
                not candidate.is_dir()
                or candidate.is_symlink()
                or candidate.is_junction()
                or candidate.resolve(strict=True).parent != root
            ):
                continue
            shutil.rmtree(candidate)
            removed += 1
        except OSError as error:
            LOGGER.warning("Cannot remove stale OLX photo batch %s: %s", candidate.name, error)
    return removed


def _validated_image_extension(content: bytes, media_type: str) -> str:
    extension = _MEDIA_EXTENSIONS.get(media_type)
    if extension is None:
        raise ExternalServiceError("OLX photo response has an unsupported media type")
    signatures = {
        "image/jpeg": content.startswith(b"\xff\xd8\xff"),
        "image/png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": len(content) >= 12
        and content.startswith(b"RIFF")
        and content[8:12] == b"WEBP",
    }
    if not signatures[media_type]:
        raise ExternalServiceError("OLX photo content does not match its declared media type")
    return extension
