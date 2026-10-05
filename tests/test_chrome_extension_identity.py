import base64
import hashlib
import json
from pathlib import Path

from ai_laptop_hunter.config.loader import load_settings


def test_manifest_public_key_matches_the_allowlisted_extension_id() -> None:
    manifest = json.loads(Path("extension/chrome/static/manifest.json").read_text(encoding="utf-8"))
    public_key = base64.b64decode(manifest["key"], validate=True)
    digest = hashlib.sha256(public_key).digest()[:16]
    extension_id = "".join(
        chr(ord("a") + nibble) for byte in digest for nibble in (byte >> 4, byte & 0x0F)
    )

    settings = load_settings(Path("config/default.toml"))

    assert settings.chrome_collector.allowed_extension_ids == (extension_id,)
    assert extension_id == "khfkkndegceoimingfldmaiheakgdhcc"


def test_rebrand_preserves_extension_security_and_packages_approved_icons() -> None:
    root = Path("extension/chrome/static")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "Cookie Fresh — сбор OLX"
    assert manifest["version"] == "0.2.5"
    assert manifest["action"]["default_title"] == manifest["name"]
    assert manifest["permissions"] == ["alarms", "storage", "tabs"]
    assert manifest["host_permissions"] == ["https://www.olx.kz/*"]
    assert manifest["content_security_policy"] == {
        "extension_pages": "script-src 'self'; object-src 'none'; "
        "connect-src ws://127.0.0.1:17654"
    }
    for size in (16, 32, 48, 128):
        assert manifest["icons"][str(size)] == f"icons/icon{size}.png"
        assert (root / manifest["icons"][str(size)]).is_file()
    popup = (root / "popup.html").read_text(encoding="utf-8")
    worker = Path("extension/chrome/src/service_worker.ts").read_text(encoding="utf-8")
    assert "Cookie Fresh — сбор OLX" in popup
    assert "AI Laptop Hunter" not in popup + worker
    assert 'const TOKEN_KEY = "pairingToken";' in worker
