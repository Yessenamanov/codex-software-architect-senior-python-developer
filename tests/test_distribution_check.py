from pathlib import Path

from scripts.check_distribution import distribution_errors


def test_distribution_check_requires_executable_assets_and_migrations(tmp_path: Path) -> None:
    distribution = tmp_path / "AI Laptop Hunter"
    internal = distribution / "_internal" / "ai_laptop_hunter"
    migrations = internal / "infrastructure" / "migrations"
    bundled = internal / "_bundled"
    extension = distribution / "chrome-extension"
    migrations.mkdir(parents=True)
    bundled.mkdir(parents=True)
    extension.mkdir(parents=True)
    for model in ("PP-OCRv6_medium_det", "PP-OCRv6_medium_rec"):
        model_directory = internal / "_bundled" / "ocr-models" / model
        model_directory.mkdir(parents=True)
        (model_directory / "inference.pdiparams").write_bytes(b"model")
    (distribution / "AI Laptop Hunter.exe").write_bytes(b"executable")
    (migrations / "0001_initial.sql").write_text("SELECT 1;", encoding="utf-8")
    for name in (
        "default.toml",
        "app_icon.png",
        "Inter-Variable.ttf",
        "OFL.txt",
        "knowledge_base.json",
        "seed_deals.json",
    ):
        (bundled / name).write_text("asset", encoding="utf-8")
    for name in (
        "content_script.js",
        "popup.css",
        "popup.html",
        "popup.js",
        "service_worker.js",
    ):
        (extension / name).write_text("asset", encoding="utf-8")
    (extension / "manifest.json").write_text(
        '{"manifest_version": 3, "content_scripts": [{"js": ["content_script.js"]}]}',
        encoding="utf-8",
    )

    assert distribution_errors(distribution) == ()

    (bundled / "default.toml").unlink()
    assert "missing runtime assets: ['default.toml']" in distribution_errors(distribution)


def test_distribution_check_requires_both_ocr_models(tmp_path: Path) -> None:
    distribution = tmp_path / "AI Laptop Hunter"
    (distribution / "AI Laptop Hunter.exe").parent.mkdir(parents=True)
    (distribution / "AI Laptop Hunter.exe").write_bytes(b"executable")

    errors = distribution_errors(distribution)

    assert "missing bundled OCR models: ['PP-OCRv6_medium_det', 'PP-OCRv6_medium_rec']" in errors


def test_distribution_check_rejects_incomplete_or_non_mv3_extension(tmp_path: Path) -> None:
    distribution = tmp_path / "AI Laptop Hunter"
    extension = distribution / "chrome-extension"
    extension.mkdir(parents=True)
    (extension / "manifest.json").write_text('{"manifest_version": 2}', encoding="utf-8")

    errors = distribution_errors(distribution)

    assert "packaged Chrome extension is not Manifest V3" in errors
    assert any(error.startswith("missing Chrome extension files:") for error in errors)
    assert "packaged Chrome extension does not inject its content bundle" in errors
