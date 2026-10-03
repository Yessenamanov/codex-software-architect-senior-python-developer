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
