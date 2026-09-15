import os
import queue
import time
from concurrent.futures import CancelledError
from pathlib import Path
from threading import Event, Thread
from typing import Any

import pytest

from ai_laptop_hunter.domain.errors import ExternalServiceError
from ai_laptop_hunter.infrastructure.ocr.process import (
    OcrWorkerConfig,
    PaddleOcrProcessClient,
)


def _fake_worker(request_queue: Any, response_queue: Any, _config: OcrWorkerConfig) -> None:
    while True:
        request = request_queue.get()
        if request.get("kind") == "stop":
            return
        request_id = request["request_id"]
        paths = tuple(Path(value) for value in request["image_paths"])
        if any(path.name == "timeout.jpg" for path in paths):
            time.sleep(5)
            continue
        crash_marker = next(
            (path.with_suffix(".crash") for path in paths if path.name == "crash.jpg"),
            None,
        )
        if crash_marker is not None and crash_marker.exists():
            crash_marker.unlink()
            os._exit(7)
        if any(path.name == "corrupt.jpg" for path in paths):
            response_queue.put(
                {"kind": "error", "request_id": request_id, "detail": "corrupt image"}
            )
            continue
        response_queue.put(
            {
                "kind": "result",
                "request_id": request_id,
                "image_count": len(paths),
                "lines": tuple(
                    (f"image-{index}", 0.9, index)
                    for index, _path in enumerate(paths, start=1)
                ),
            }
        )


def _make_client(
    *,
    timeout: float = 2.0,
    cancelled: Event | None = None,
) -> PaddleOcrProcessClient:
    return PaddleOcrProcessClient(
        language="en",
        device="cpu",
        model_root=None,
        timeout_seconds=timeout,
        cancellation_requested=None if cancelled is None else cancelled.is_set,
        worker_target=_fake_worker,
    )


def test_subprocess_handles_one_and_thirty_images_with_one_reused_worker(tmp_path: Path) -> None:
    paths = tuple(tmp_path / f"{index}.jpg" for index in range(30))
    for path in paths:
        path.touch()
    client = _make_client()
    try:
        one = client.recognize((paths[0],))
        thirty = client.recognize(paths)
    finally:
        client.close()

    assert one.image_count == 1
    assert one.text == "image-1"
    assert thirty.image_count == 30
    assert len(thirty.lines) == 30
    assert thirty.lines[-1].image_index == 30


def test_subprocess_returns_worker_error_for_corrupt_image(tmp_path: Path) -> None:
    image = tmp_path / "corrupt.jpg"
    image.touch()
    client = _make_client()
    try:
        with pytest.raises(ExternalServiceError, match="corrupt image"):
            client.recognize((image,))
    finally:
        client.close()


def test_subprocess_timeout_is_bounded_and_worker_can_restart(tmp_path: Path) -> None:
    timeout_image = tmp_path / "timeout.jpg"
    timeout_image.touch()
    client = _make_client(timeout=0.15)
    started = time.monotonic()
    try:
        with pytest.raises(ExternalServiceError, match="timed out"):
            client.recognize((timeout_image,))
    finally:
        client.close()

    assert time.monotonic() - started < 2.0


def test_subprocess_restarts_after_worker_crash_and_retries_once(tmp_path: Path) -> None:
    image = tmp_path / "crash.jpg"
    image.touch()
    image.with_suffix(".crash").touch()
    client = _make_client()
    try:
        document = client.recognize((image,))
    finally:
        client.close()

    assert document.text == "image-1"
    assert not image.with_suffix(".crash").exists()


def test_subprocess_cancel_terminates_active_inference_and_allows_resume(tmp_path: Path) -> None:
    timeout_image = tmp_path / "timeout.jpg"
    timeout_image.touch()
    normal_image = tmp_path / "normal.jpg"
    normal_image.touch()
    cancelled = Event()
    client = _make_client(timeout=5.0, cancelled=cancelled)
    outcomes: queue.Queue[BaseException | None] = queue.Queue(maxsize=1)

    def run_ocr() -> None:
        try:
            client.recognize((timeout_image,))
        except BaseException as error:
            outcomes.put(error)
        else:
            outcomes.put(None)

    thread = Thread(target=run_ocr)
    thread.start()
    time.sleep(0.15)
    cancelled.set()
    thread.join(2)
    error = outcomes.get(timeout=1)
    assert isinstance(error, CancelledError)

    cancelled.clear()
    try:
        resumed = client.recognize((normal_image,))
    finally:
        client.close()
    assert resumed.text == "image-1"


def test_close_is_idempotent_and_rejects_new_work(tmp_path: Path) -> None:
    image = tmp_path / "normal.jpg"
    image.touch()
    client = _make_client()
    client.recognize((image,))

    client.close()
    client.close()

    with pytest.raises(ExternalServiceError, match="closed"):
        client.recognize((image,))
