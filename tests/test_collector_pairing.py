from pathlib import Path

from ai_laptop_hunter.infrastructure.collector.pairing import PairingTokenStore


def test_pairing_token_is_persistent_and_not_short(tmp_path: Path) -> None:
    store = PairingTokenStore(tmp_path / "private" / "chrome-pairing.json")

    first = store.load_or_create().get_secret_value()
    second = store.load_or_create().get_secret_value()

    assert first == second
    assert len(first) >= 32
