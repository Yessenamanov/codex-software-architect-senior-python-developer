"""Bounded, restartable PaddleOCR subprocess client.

The desktop process never imports or executes PaddleOCR inference. One spawned child owns
one long-lived Paddle engine and services a queue with capacity one. Cancellation and
hung inference are handled by terminating that child and lazily starting a clean one.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import queue
import sys
import time
from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any, Final, cast
from uuid import uuid4

from ai_laptop_hunter.domain.errors import ExternalServiceError
from ai_laptop_hunter.domain.ocr import OcrDocument, OcrLine

LOGGER = logging.getLogger(__name__)
_POLL_SECONDS: Final = 0.05
_STOP_GRACE_SECONDS: Final = 2.0
_MAX_WORKER_RETRIES: Final = 1


@dataclass(frozen=True, slots=True)
class OcrWorkerConfig:
    language: str | None
    device: str | None
    model_root: str | None


WorkerTarget = Callable[[Any, Any, OcrWorkerConfig], None]


class PaddleOcrProcessClient:
    """Serialize OCR requests through one bounded long-lived spawned process."""

    def __init__(
        self,
        *,
        language: str | None,
        device: str | None,
        model_root: Path | None,
        timeout_seconds: float,
        cancellation_requested: Callable[[], bool] | None = None,
        worker_target: WorkerTarget | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("OCR timeout must be positive")
        self._config = OcrWorkerConfig(
            language=language,
            device=device,
            model_root=None if model_root is None else str(model_root),
        )
        self._timeout_seconds = timeout_seconds
        self._cancellation_requested = cancellation_requested or (lambda: False)
        self._worker_target = worker_target or _paddle_worker_main
        self._context = multiprocessing.get_context("spawn")
        self._request_queue: Any | None = None
        self._response_queue: Any | None = None
        self._process: multiprocessing.Process | None = None
        self._lock = Lock()
        self._closed = False

    def recognize(self, image_paths: tuple[Path, ...]) -> OcrDocument:
        """Recognize one bounded batch, restarting once after worker death/timeout."""
        if len(image_paths) > 50:
            raise ExternalServiceError("OCR request exceeds the 50-image safety limit")
        for path in image_paths:
            if not path.is_file():
                raise ExternalServiceError(f"OCR input file does not exist: {path}")
        with self._lock:
            if self._closed:
                raise ExternalServiceError("OCR worker is closed")
            if self._cancellation_requested():
                raise CancelledError
            last_error: ExternalServiceError | None = None
            for attempt in range(_MAX_WORKER_RETRIES + 1):
                try:
                    return self._recognize_once(image_paths)
                except CancelledError:
                    self._terminate_worker()
                    raise
                except _WorkerRestartRequired as error:
                    last_error = ExternalServiceError(str(error))
                    self._terminate_worker()
                    if attempt >= _MAX_WORKER_RETRIES:
                        raise last_error from error
            raise last_error or ExternalServiceError("OCR worker failed")

    def cancel_active(self) -> None:
        """Force any active Paddle predict to stop; the next request starts a clean child."""
        with self._lock:
            self._terminate_worker()

    def close(self) -> None:
        """Stop the worker gracefully, then terminate it if it does not exit promptly."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            process = self._process
            request_queue = self._request_queue
            if process is not None and process.is_alive() and request_queue is not None:
                try:
                    request_queue.put_nowait({"kind": "stop"})
                except (OSError, ValueError, queue.Full):
                    pass
                process.join(_STOP_GRACE_SECONDS)
            self._terminate_worker()

    def _recognize_once(self, image_paths: tuple[Path, ...]) -> OcrDocument:
        self._ensure_worker()
        request_queue = self._request_queue
        response_queue = self._response_queue
        process = self._process
        if request_queue is None or response_queue is None or process is None:
            raise _WorkerRestartRequired("OCR worker did not initialize")
        request_id = uuid4().hex
        deadline = time.monotonic() + self._timeout_seconds
        payload = {
            "kind": "recognize",
            "request_id": request_id,
            "image_paths": tuple(str(path) for path in image_paths),
        }
        while True:
            self._raise_if_cancelled()
            self._raise_if_worker_dead(process)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _WorkerRestartRequired("OCR request timed out before dispatch")
            try:
                request_queue.put(payload, timeout=min(_POLL_SECONDS, remaining))
                break
            except queue.Full:
                continue
            except (OSError, ValueError) as error:
                raise _WorkerRestartRequired("OCR request queue is unavailable") from error

        while True:
            self._raise_if_cancelled()
            self._raise_if_worker_dead(process)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _WorkerRestartRequired("OCR inference timed out")
            try:
                response = response_queue.get(timeout=min(_POLL_SECONDS, remaining))
            except queue.Empty:
                continue
            except (OSError, ValueError) as error:
                raise _WorkerRestartRequired("OCR response queue is unavailable") from error
            if not isinstance(response, dict):
                raise _WorkerRestartRequired("OCR worker returned a malformed response")
            if response.get("request_id") != request_id:
                # A response from a superseded request must never satisfy this request.
                continue
            if response.get("kind") == "result":
                return _decode_document(response)
            if response.get("kind") == "error":
                detail = response.get("detail")
                raise ExternalServiceError(
                    str(detail)[:1000] if detail else "OCR worker reported an error"
                )
            raise _WorkerRestartRequired("OCR worker returned an unknown response")

    def _ensure_worker(self) -> None:
        process = self._process
        if process is not None and process.is_alive():
            return
        self._terminate_worker()
        request_queue = self._context.Queue(maxsize=1)
        response_queue = self._context.Queue(maxsize=1)
        process = self._context.Process(
            target=self._worker_target,
            args=(request_queue, response_queue, self._config),
            name="ai-laptop-hunter-ocr",
            daemon=True,
        )
        process.start()
        self._request_queue = request_queue
        self._response_queue = response_queue
        self._process = process

    def _raise_if_cancelled(self) -> None:
        if self._cancellation_requested():
            raise CancelledError

    @staticmethod
    def _raise_if_worker_dead(process: multiprocessing.Process) -> None:
        if not process.is_alive():
            raise _WorkerRestartRequired(
                f"OCR worker exited unexpectedly (exit code {process.exitcode})"
            )

    def _terminate_worker(self) -> None:
        process = self._process
        request_queue = self._request_queue
        response_queue = self._response_queue
        self._process = None
        self._request_queue = None
        self._response_queue = None
        if process is not None:
            if process.is_alive():
                process.terminate()
                process.join(_STOP_GRACE_SECONDS)
                if process.is_alive() and hasattr(process, "kill"):
                    process.kill()
                    process.join(_STOP_GRACE_SECONDS)
            else:
                process.join(timeout=0)
            try:
                process.close()
            except ValueError:
                pass
        for candidate in (request_queue, response_queue):
            if candidate is not None:
                try:
                    candidate.close()
                    candidate.join_thread()
                except (OSError, ValueError):
                    pass


class _WorkerRestartRequired(RuntimeError):
    pass


def _paddle_worker_main(request_queue: Any, response_queue: Any, config: OcrWorkerConfig) -> None:
    """Child entry point. PaddleOCR is imported and constructed only in this process."""
    _limit_cpu_threads()
    _set_below_normal_priority()
    try:
        from ai_laptop_hunter.infrastructure.ocr.paddle import create_local_paddle_ocr

        engine = create_local_paddle_ocr(
            language=config.language,
            device=config.device,
            model_root=None if config.model_root is None else Path(config.model_root),
        )
    except Exception as error:
        _put_worker_response(
            response_queue,
            {"kind": "startup_error", "request_id": None, "detail": _safe_error(error)},
        )
        return

    while True:
        try:
            request = request_queue.get()
        except (EOFError, OSError, ValueError):
            return
        if not isinstance(request, dict):
            continue
        if request.get("kind") == "stop":
            return
        if request.get("kind") != "recognize":
            continue
        request_id = request.get("request_id")
        raw_paths = request.get("image_paths")
        if not isinstance(request_id, str) or not isinstance(raw_paths, tuple):
            continue
        try:
            paths = tuple(Path(cast(str, path)) for path in raw_paths if isinstance(path, str))
            if len(paths) != len(raw_paths):
                raise ValueError("OCR request contains an invalid path")
            document = engine.recognize(paths)
            _put_worker_response(
                response_queue,
                {
                    "kind": "result",
                    "request_id": request_id,
                    "image_count": document.image_count,
                    "lines": tuple(
                        (line.text, float(line.confidence), line.image_index)
                        for line in document.lines
                    ),
                },
            )
        except BaseException as error:
            _put_worker_response(
                response_queue,
                {"kind": "error", "request_id": request_id, "detail": _safe_error(error)},
            )


def _decode_document(response: dict[str, object]) -> OcrDocument:
    raw_count = response.get("image_count")
    raw_lines = response.get("lines")
    if (
        not isinstance(raw_count, int)
        or isinstance(raw_count, bool)
        or not isinstance(raw_lines, tuple)
    ):
        raise _WorkerRestartRequired("OCR worker result has an invalid shape")
    lines: list[OcrLine] = []
    try:
        for item in raw_lines:
            if not isinstance(item, tuple) or len(item) != 3:
                raise ValueError("invalid line tuple")
            text, confidence, image_index = item
            if not isinstance(text, str) or not isinstance(image_index, int):
                raise ValueError("invalid OCR result types")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
                raise ValueError("invalid OCR confidence")
            lines.append(OcrLine(text, float(confidence), image_index))
        return OcrDocument(lines=tuple(lines), image_count=raw_count)
    except (TypeError, ValueError) as error:
        raise _WorkerRestartRequired("OCR worker result failed validation") from error


def _put_worker_response(response_queue: Any, payload: dict[str, object]) -> None:
    try:
        response_queue.put(payload, timeout=1.0)
    except (OSError, ValueError, queue.Full):
        return


def _limit_cpu_threads() -> None:
    for name in (
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ):
        os.environ[name] = "1"


def _set_below_normal_priority() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        below_normal_priority_class = 0x00004000
        kernel32 = ctypes.windll.kernel32
        process = kernel32.GetCurrentProcess()
        if not kernel32.SetPriorityClass(process, below_normal_priority_class):
            LOGGER.warning("Could not lower OCR worker process priority")
    except (AttributeError, OSError):
        LOGGER.warning("Could not lower OCR worker process priority", exc_info=True)


def _safe_error(error: BaseException) -> str:
    text = " ".join(str(error).split()) or type(error).__name__
    return text[:1000]
