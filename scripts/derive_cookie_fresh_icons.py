"""Derive transparent packaged sizes from the unchanged approved Cookie Fresh artwork."""
from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QPainterPath

_ROOT = Path(__file__).resolve().parents[1]


def derive_icons() -> None:
    source = QImage(str(_ROOT / "resources/icons/approved_artwork.png"))
    if source.size().width() != 256 or source.size().height() != 256:
        raise ValueError("Approved source artwork must remain 256 × 256")
    # Source-coordinate silhouettes remove only the board and its outer shadow.
    # All retained cookie/radar RGB pixels are from the approved artwork.
    outline = QPainterPath(QPointF(129, 40))
    outline.cubicTo(75, 38, 38, 72, 30, 129)
    outline.cubicTo(22, 184, 65, 225, 117, 227)
    outline.cubicTo(174, 230, 207, 188, 205, 132)
    outline.lineTo(197, 132)
    outline.cubicTo(199, 91, 175, 62, 129, 56)
    outline.closeSubpath()
    for points in (
        ((185, 27), (192, 30), (198, 37), (195, 43), (184, 48), (179, 43), (178, 35)),
        ((159, 45), (167, 47), (172, 53), (168, 59), (162, 62), (154, 57), (153, 49)),
        ((198, 61), (209, 64), (216, 70), (216, 78), (211, 83), (201, 88), (193, 83),
         (189, 72), (191, 65)),
        ((209, 102), (215, 103), (219, 109), (218, 116), (211, 120), (205, 117),
         (202, 110), (205, 104)),
    ):
        outline.moveTo(QPointF(*points[0]))
        for point in points[1:]:
            outline.lineTo(QPointF(*point))
        outline.closeSubpath()
    mask = QImage(1024, 1024, QImage.Format.Format_ARGB32_Premultiplied)
    mask.fill(Qt.GlobalColor.transparent)
    painter = QPainter(mask)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(4, 4)
    painter.fillPath(outline, Qt.GlobalColor.white)
    painter.end()
    mask = mask.scaled(256, 256, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
    result = source.convertToFormat(QImage.Format.Format_ARGB32)
    for y in range(256):
        for x in range(256):
            color = result.pixelColor(x, y)
            color.setAlpha(mask.pixelColor(x, y).alpha())
            result.setPixelColor(x, y, color)
    result.save(str(_ROOT / "resources/icons/app_icon.png"))
    for size in (16, 32, 48, 128):
        result.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                      Qt.TransformationMode.SmoothTransformation).save(
            str(_ROOT / f"extension/chrome/static/icons/icon{size}.png")
        )
    frames: list[tuple[int, bytes]] = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        image = result.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        frames.append((size, bytes(data)))
    offset = 6 + 16 * len(frames)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(frames)))
    for size, payload in frames:
        dimension = size if size < 256 else 0
        directory.extend(struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32,
                                     len(payload), offset))
        offset += len(payload)
    (_ROOT / "resources/icons/app_icon.ico").write_bytes(
        bytes(directory) + b"".join(payload for _, payload in frames)
    )


if __name__ == "__main__":
    derive_icons()
