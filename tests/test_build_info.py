import json
from pathlib import Path

import pytest

from ai_laptop_hunter.__about__ import __version__
from ai_laptop_hunter.build_info import build_info_json, current_build_info


def test_source_build_info_is_explicitly_development(tmp_path: Path) -> None:
    info = current_build_info(tmp_path)

    assert info.app_version == __version__
    assert info.git_sha == "development"
    assert info.short_git_sha == "development"


def test_packaged_build_info_reads_exact_full_and_short_sha(tmp_path: Path) -> None:
    bundled = tmp_path / "_bundled"
    bundled.mkdir()
    sha = "0123456789abcdef0123456789abcdef01234567"
    (bundled / "build_manifest.json").write_text(
        json.dumps(
            {
                "app_version": __version__,
                "git_sha": sha,
                "short_git_sha": sha[:12],
            }
        ),
        encoding="utf-8",
    )

    info = current_build_info(tmp_path)
    payload = json.loads(build_info_json(tmp_path))

    assert info.git_sha == sha
    assert info.short_git_sha == sha[:12]
    assert payload == {
        "app_version": __version__,
        "git_sha": sha,
        "short_git_sha": sha[:12],
    }


@pytest.mark.parametrize(
    "manifest",
    [
        {"app_version": "9.9.9", "git_sha": "a" * 40, "short_git_sha": "a" * 12},
        {"app_version": __version__, "git_sha": "stale", "short_git_sha": "stale"},
        {"app_version": __version__, "git_sha": "b" * 40, "short_git_sha": "wrong"},
    ],
)
def test_packaged_build_info_rejects_mismatch(manifest: dict[str, str], tmp_path: Path) -> None:
    bundled = tmp_path / "_bundled"
    bundled.mkdir()
    (bundled / "build_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(RuntimeError):
        current_build_info(tmp_path)
