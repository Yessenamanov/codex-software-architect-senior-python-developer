from pathlib import Path


def test_installer_build_never_reuses_existing_distribution() -> None:
    installer = Path("scripts/build_installer.ps1").read_text(encoding="utf-8")
    windows = Path("scripts/build_windows.ps1").read_text(encoding="utf-8")

    assert "scripts\\build_windows.ps1" in installer
    assert "Fresh build did not produce build_manifest.json" in installer
    assert "Remove-Item -LiteralPath $path -Recurse -Force" in windows
    assert "$distributionRoot" in windows
    assert "$buildRoot" in windows
    assert "git -C $projectRoot rev-parse HEAD" in windows
    assert "build_manifest.json" in windows
    assert "--build-info" in windows


def test_release_scripts_hard_fail_on_build_identity_mismatch() -> None:
    windows = Path("scripts/build_windows.ps1").read_text(encoding="utf-8")
    installer = Path("scripts/build_installer.ps1").read_text(encoding="utf-8")

    assert "Packaged executable Git SHA mismatch" in windows
    assert "Source HEAD changed after fresh distribution build" in installer
    assert "Source HEAD changed during installer build" in installer
    assert "release-metadata.json" in installer
