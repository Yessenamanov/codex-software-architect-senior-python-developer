"""Runtime build identity for source, packaged diagnostics, and release verification."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from ai_laptop_hunter.__about__ import __version__


@dataclass(frozen=True, slots=True)
class BuildInfo:
    app_version: str
    git_sha: str
    short_git_sha: str


def current_build_info(package_root: Path | None = None) -> BuildInfo:
    root = package_root or Path(__file__).resolve().parent
    manifest = root / "_bundled" / "build_manifest.json"
    if not manifest.is_file():
        return BuildInfo(__version__, "development", "development")
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    version = payload.get("app_version")
    git_sha = payload.get("git_sha")
    short_sha = payload.get("short_git_sha")
    if not isinstance(version, str) or version != __version__:
        raise RuntimeError("Packaged build manifest version does not match the application")
    if not isinstance(git_sha, str) or len(git_sha) != 40:
        raise RuntimeError("Packaged build manifest contains an invalid Git SHA")
    if not isinstance(short_sha, str) or short_sha != git_sha[:12]:
        raise RuntimeError("Packaged build manifest contains an invalid short Git SHA")
    return BuildInfo(version, git_sha, short_sha)


def build_info_json(package_root: Path | None = None) -> str:
    return json.dumps(
        asdict(current_build_info(package_root)),
        sort_keys=True,
        separators=(",", ":"),
    )
