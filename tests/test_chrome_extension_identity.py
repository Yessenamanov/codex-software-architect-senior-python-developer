import base64
import hashlib
import json
from pathlib import Path

from ai_laptop_hunter.config.loader import load_settings


def test_manifest_public_key_matches_the_allowlisted_extension_id() -> None:
    manifest = json.loads(
        Path("extension/chrome/static/manifest.json").read_text(encoding="utf-8")
    )
    public_key = base64.b64decode(manifest["key"], validate=True)
    digest = hashlib.sha256(public_key).digest()[:16]
    extension_id = "".join(
        chr(ord("a") + nibble)
        for byte in digest
        for nibble in (byte >> 4, byte & 0x0F)
    )

    settings = load_settings(Path("config/default.toml"))

    assert settings.chrome_collector.allowed_extension_ids == (extension_id,)
