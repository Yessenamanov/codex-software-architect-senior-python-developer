import struct
from pathlib import Path


def test_approved_icon_derivatives_are_square_and_cover_packaged_sizes() -> None:
    for path, size in [
        (Path("resources/icons/app_icon.png"), 256),
        *((Path(f"extension/chrome/static/icons/icon{size}.png"), size)
          for size in (16, 32, 48, 128)),
    ]:
        payload = path.read_bytes()
        assert payload[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", payload[16:24]) == (size, size)
    ico = Path("resources/icons/app_icon.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", ico[:6])
    assert (reserved, kind) == (0, 1)
    dimensions = {
        (ico[6 + index * 16] or 256, ico[7 + index * 16] or 256)
        for index in range(count)
    }
    assert dimensions == {(size, size) for size in (16, 24, 32, 48, 64, 128, 256)}


def test_packaged_icons_have_transparent_outer_corners_and_no_board_residue() -> None:
    from PySide6.QtGui import QImage

    for path in (
        Path("resources/icons/app_icon.png"),
        *(Path(f"extension/chrome/static/icons/icon{size}.png") for size in (16, 32, 48, 128)),
    ):
        image = QImage(str(path))
        assert image.hasAlphaChannel()
        edge = image.width() - 1
        for x, y in ((0, 0), (edge, 0), (0, edge), (edge, edge),
                     (0, image.height() // 2), (edge, image.height() // 2)):
            assert image.pixelColor(x, y).alpha() == 0
    image = QImage("resources/icons/app_icon.png")
    approved = QImage("resources/icons/approved_artwork.png")
    # Identity-sensitive pixels within cookie and radar retain approved source colors.
    for x, y in ((70, 100), (100, 170), (145, 110), (173, 117), (155, 165)):
        assert image.pixelColor(x, y) == approved.pixelColor(x, y)
    assert image.pixelColor(25, 25).alpha() == 0
    assert image.pixelColor(235, 235).alpha() == 0


def test_every_installer_ico_frame_preserves_transparent_corners() -> None:
    from PySide6.QtGui import QImage

    payload = Path("resources/icons/app_icon.ico").read_bytes()
    count = struct.unpack("<H", payload[4:6])[0]
    for index in range(count):
        entry = payload[6 + index * 16:22 + index * 16]
        length, offset = struct.unpack("<II", entry[8:16])
        image = QImage.fromData(payload[offset:offset + length])
        assert not image.isNull()
        assert image.hasAlphaChannel()
        maximum = image.width() - 1
        for x, y in ((0, 0), (maximum, 0), (0, maximum), (maximum, maximum)):
            assert image.pixelColor(x, y).alpha() == 0
