"""Fail when a versioned text artifact is not valid UTF-8 or contains replacement text."""

from __future__ import annotations

import subprocess
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    completed = subprocess.run(  # noqa: S603, S607 - fixed developer command, no user input
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    failures: list[str] = []
    for raw_name in completed.stdout.split(b"\0"):
        if not raw_name:
            continue
        path = root / raw_name.decode("utf-8")
        if not path.is_file() or path.suffix.lower() not in _TEXT_SUFFIXES:
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            failures.append(f"{path.relative_to(root)}: {error}")
            continue
        if "\N{REPLACEMENT CHARACTER}" in content:
            failures.append(f"{path.relative_to(root)}: contains U+FFFD replacement text")

    if failures:
        print("Invalid UTF-8 text artifacts:")
        for failure in failures:
            print(f"- {failure}")
        return 1
    print("All versioned text artifacts are valid UTF-8.")
    return 0


_TEXT_SUFFIXES = frozenset(
    {
        ".json",
        ".iss",
        ".md",
        ".py",
        ".ps1",
        ".spec",
        ".sql",
        ".toml",
        ".txt",
        ".yml",
        ".yaml",
    }
)


if __name__ == "__main__":
    raise SystemExit(main())
