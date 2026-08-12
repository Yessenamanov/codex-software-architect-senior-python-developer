from pathlib import Path
from zipfile import ZipFile

from scripts.check_wheel import REQUIRED_ASSETS, missing_assets


def test_wheel_check_requires_all_runtime_assets(tmp_path: Path) -> None:
    complete = tmp_path / "complete.whl"
    with ZipFile(complete, "w") as wheel:
        for name in REQUIRED_ASSETS:
            wheel.writestr(name, "asset")
    assert missing_assets(complete) == frozenset()

    incomplete = tmp_path / "incomplete.whl"
    with ZipFile(incomplete, "w") as wheel:
        wheel.writestr("ai_laptop_hunter/__init__.py", "")
    assert missing_assets(incomplete) == REQUIRED_ASSETS
