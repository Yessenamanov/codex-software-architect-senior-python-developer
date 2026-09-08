"""Run OCR through the packaged executable and its embedded model files."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


def main(arguments: list[str] | None = None) -> int:
    values = sys.argv[1:] if arguments is None else arguments
    if len(values) != 2:
        print("Usage: smoke_packaged_ocr.py <distribution> <work-root>")
        return 2
    distribution = Path(values[0]).resolve()
    work_root = Path(values[1]).resolve() / f"packaged-ocr-smoke-{uuid4().hex}"
    work_root.mkdir(parents=True)
    image_path = work_root / "ocr-smoke.png"
    _write_image(image_path)
    environment = dict(os.environ)
    environment["LOCALAPPDATA"] = str(work_root / "local-app-data")
    completed = subprocess.run(  # noqa: S603 - fixed verified executable, no shell
        [str(distribution / "AI Laptop Hunter.exe"), "--smoke-ocr", str(image_path)],
        cwd=work_root,
        env=environment,
        check=False,
        timeout=120,
    )
    if completed.returncode != 0:
        log = (
            work_root
            / "local-app-data"
            / "AI Laptop Hunter"
            / "logs"
            / "application.log"
        )
        detail = log.read_text(encoding="utf-8") if log.is_file() else "no application log"
        raise RuntimeError(
            f"Packaged OCR smoke test failed with code {completed.returncode}:\n{detail}"
        )
    print(f"Packaged OCR smoke test passed: {work_root}")
    return 0


def _write_image(path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1280, 240), "white")
    font_path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"
    font = ImageFont.truetype(str(font_path), 64)
    ImageDraw.Draw(image).text((45, 70), "AI LAPTOP HUNTER 16 GB RAM", fill="black", font=font)
    image.save(path)


if __name__ == "__main__":
    raise SystemExit(main())
