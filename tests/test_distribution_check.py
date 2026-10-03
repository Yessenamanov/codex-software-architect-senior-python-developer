import json
from pathlib import Path

from scripts.check_distribution import distribution_errors


def test_distribution_check_requires_executable_assets_and_migrations(tmp_path: Path) -> None:
    distribution = tmp_path / "Cookie Fresh"
    internal = distribution / "_internal" / "ai_laptop_hunter"
    migrations = internal / "infrastructure" / "migrations"
    bundled = internal / "_bundled"
    extension = distribution / "chrome-extension"
    migrations.mkdir(parents=True)
    bundled.mkdir(parents=True)
    extension.mkdir(parents=True)
    translations = distribution / "_internal" / "PySide6" / "translations"
    translations.mkdir(parents=True)
    (translations / "qtbase_ru.qm").write_bytes(b"translation")
    for model in ("PP-OCRv6_medium_det", "PP-OCRv6_medium_rec"):
        model_directory = internal / "_bundled" / "ocr-models" / model
        model_directory.mkdir(parents=True)
        (model_directory / "inference.pdiparams").write_bytes(b"model")
    (distribution / "Cookie Fresh.exe").write_bytes(b"executable")
    (migrations / "0001_initial.sql").write_text("SELECT 1;", encoding="utf-8")
    (migrations / "0011_deal_evaluations.sql").write_text("SELECT 1;", encoding="utf-8")
    (migrations / "0012_deal_hot_notifications.sql").write_text("SELECT 1;", encoding="utf-8")
    (migrations / "0013_human_deal_label_binding.sql").write_text("SELECT 1;", encoding="utf-8")
    (migrations / "0014_current_listing_snapshot.sql").write_text("SELECT 1;", encoding="utf-8")
    for name in (
        "default.toml",
        "app_icon.png",
        "Inter-Variable.ttf",
        "OFL.txt",
        "knowledge_base.json",
        "hardware_catalog.v1.json",
        "deal_policy.v1.json",
        "seed_deals.json",
    ):
        (bundled / name).write_text("asset", encoding="utf-8")
    (bundled / "build_manifest.json").write_text(
        json.dumps(
            {
                "app_version": "0.1.0",
                "git_sha": "a" * 40,
                "short_git_sha": "a" * 12,
            }
        ),
        encoding="utf-8",
    )
    for name in (
        "content_script.js",
        "popup.css",
        "popup.html",
        "popup.js",
        "popup_copy.js",
        "service_worker.js",
    ):
        (extension / name).write_text("asset", encoding="utf-8")
    (extension / "icons").mkdir()
    for size in (16, 32, 48, 128):
        (extension / "icons" / f"icon{size}.png").write_bytes(b"icon")
    (extension / "manifest.json").write_text(
        '{"manifest_version": 3, "content_scripts": [{"js": ["content_script.js"]}]}',
        encoding="utf-8",
    )

    assert distribution_errors(distribution) == ()

    (translations / "qtbase_ru.qm").unlink()
    assert distribution_errors(distribution) == (
        "missing Russian Qt dialog translation (qtbase_ru.qm)",
    )
    (translations / "qtbase_ru.qm").write_bytes(b"translation")

    (extension / "icons" / "icon128.png").unlink()
    assert distribution_errors(distribution) == (
        "missing Chrome extension files: ['icons/icon128.png']",
    )
    (extension / "icons" / "icon128.png").write_bytes(b"icon")

    (migrations / "0013_human_deal_label_binding.sql").unlink()
    assert distribution_errors(distribution) == ("missing packaged Stage 7A migration",)
    (migrations / "0013_human_deal_label_binding.sql").write_text("SELECT 1;", encoding="utf-8")

    (migrations / "0014_current_listing_snapshot.sql").unlink()
    assert distribution_errors(distribution) == (
        "missing packaged current snapshot migration (0014_current_listing_snapshot.sql)",
    )
    (migrations / "0014_current_listing_snapshot.sql").write_text("SELECT 1;", encoding="utf-8")

    (migrations / "0011_deal_evaluations.sql").unlink()
    assert "missing packaged Stage 4A migration" in distribution_errors(distribution)
    (migrations / "0011_deal_evaluations.sql").write_text("SELECT 1;", encoding="utf-8")

    (migrations / "0012_deal_hot_notifications.sql").unlink()
    assert "missing packaged Stage 4B migration" in distribution_errors(distribution)
    (migrations / "0012_deal_hot_notifications.sql").write_text("SELECT 1;", encoding="utf-8")

    (bundled / "hardware_catalog.v1.json").unlink()
    assert "missing runtime assets: ['hardware_catalog.v1.json']" in distribution_errors(
        distribution
    )
    (distribution / "hardware_catalog.v1.json").write_text("wrong location", encoding="utf-8")
    assert "missing runtime assets: ['hardware_catalog.v1.json']" in distribution_errors(
        distribution
    )
    (bundled / "hardware_catalog.v1.json").write_text("asset", encoding="utf-8")

    (bundled / "default.toml").unlink()
    assert "missing runtime assets: ['default.toml']" in distribution_errors(distribution)


def test_distribution_check_rejects_invalid_build_identity(tmp_path: Path) -> None:
    distribution = tmp_path / "Cookie Fresh"
    manifest = distribution / "_internal" / "ai_laptop_hunter" / "_bundled" / "build_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"app_version": "0.1.0", "git_sha": "stale", "short_git_sha": "stale"}),
        encoding="utf-8",
    )

    errors = distribution_errors(distribution)

    assert "packaged build identity has an invalid Git SHA" in errors
    assert "packaged build identity has an invalid short Git SHA" in errors


def test_distribution_check_requires_both_ocr_models(tmp_path: Path) -> None:
    distribution = tmp_path / "Cookie Fresh"
    (distribution / "Cookie Fresh.exe").parent.mkdir(parents=True)
    (distribution / "Cookie Fresh.exe").write_bytes(b"executable")

    errors = distribution_errors(distribution)

    assert "missing bundled OCR models: ['PP-OCRv6_medium_det', 'PP-OCRv6_medium_rec']" in errors


def test_distribution_check_rejects_incomplete_or_non_mv3_extension(tmp_path: Path) -> None:
    distribution = tmp_path / "Cookie Fresh"
    extension = distribution / "chrome-extension"
    extension.mkdir(parents=True)
    (extension / "manifest.json").write_text('{"manifest_version": 2}', encoding="utf-8")

    errors = distribution_errors(distribution)

    assert "packaged Chrome extension is not Manifest V3" in errors
    assert any(error.startswith("missing Chrome extension files:") for error in errors)
    assert "packaged Chrome extension does not inject its content bundle" in errors
