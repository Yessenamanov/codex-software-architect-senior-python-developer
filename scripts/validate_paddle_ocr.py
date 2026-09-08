"""Download and validate the local PaddleOCR models on a Windows target."""

from __future__ import annotations

import argparse
import os
from importlib.metadata import version
from pathlib import Path
from time import perf_counter


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("data/ocr-runtime"),
        help="Private model/cache directory (default: data/ocr-runtime).",
    )
    parser.add_argument("--language", default="en")
    parser.add_argument("--device", default="cpu")
    return parser.parse_args()


def _prepare_private_runtime(cache_dir: Path) -> Path:
    resolved = cache_dir.expanduser().resolve()
    home = resolved / "home"
    paddlex = resolved / "paddlex"
    for directory in (home, home / ".cache", paddlex):
        directory.mkdir(parents=True, exist_ok=True)
    # Keep all model downloads and incidental Paddle caches inside the selected
    # private directory. These process-local overrides do not alter Windows settings.
    os.environ["USERPROFILE"] = str(home)
    os.environ["XDG_CACHE_HOME"] = str(home / ".cache")
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(paddlex)
    os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "BOS")
    return resolved


def _write_validation_image(cache_dir: Path) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    image_path = cache_dir / "hardware-spec.png"
    image = Image.new("RGB", (1280, 360), "white")
    font_path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"
    font = ImageFont.truetype(str(font_path), 64)
    ImageDraw.Draw(image).multiline_text(
        (45, 40),
        "Intel Core i7-1165G7\n16 GB RAM   512 GB SSD",
        fill="black",
        font=font,
        spacing=28,
    )
    image.save(image_path)
    return image_path


def main() -> int:
    args = _arguments()
    cache_dir = _prepare_private_runtime(args.cache_dir)
    image_path = _write_validation_image(cache_dir)

    from ai_laptop_hunter.infrastructure.ocr.paddle import create_local_paddle_ocr

    started = perf_counter()
    document = create_local_paddle_ocr(
        language=args.language,
        device=args.device,
        model_root=cache_dir / "paddlex" / "official_models",
    ).recognize((image_path,))
    elapsed = perf_counter() - started
    text = document.text.casefold()
    required = ("i7-1165g7", "16 gb ram", "512 gb ssd")
    missing = tuple(token for token in required if token not in text)
    provenance_valid = (
        document.image_count == 1
        and len(document.images) == 1
        and document.images[0].image_index == 1
        and all(line.image_index == 1 for line in document.lines)
    )

    print(f"PaddlePaddle {version('paddlepaddle')}; PaddleOCR {version('paddleocr')}")
    print(f"Inference: {elapsed:.3f}s on {args.device}")
    for line in document.lines:
        print(f"{line.confidence:.4f}\t{line.text}")
    if missing:
        print(f"Validation failed; missing expected tokens: {', '.join(missing)}")
        return 1
    if not provenance_valid:
        print("Validation failed; per-photo OCR provenance is incomplete")
        return 1
    print("Local PaddleOCR validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
