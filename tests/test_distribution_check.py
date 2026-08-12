from pathlib import Path

from scripts.check_distribution import distribution_errors


def test_distribution_check_requires_executable_assets_and_migrations(tmp_path: Path) -> None:
    distribution = tmp_path / "AI Laptop Hunter"
    internal = distribution / "_internal" / "ai_laptop_hunter"
    migrations = internal / "infrastructure" / "migrations"
    bundled = internal / "_bundled"
    migrations.mkdir(parents=True)
    bundled.mkdir(parents=True)
    (distribution / "AI Laptop Hunter.exe").write_bytes(b"executable")
    (migrations / "0001_initial.sql").write_text("SELECT 1;", encoding="utf-8")
    for name in ("default.toml", "knowledge_base.json", "seed_deals.json"):
        (bundled / name).write_text("asset", encoding="utf-8")

    assert distribution_errors(distribution) == ()

    (bundled / "default.toml").unlink()
    assert "missing runtime assets: ['default.toml']" in distribution_errors(distribution)
