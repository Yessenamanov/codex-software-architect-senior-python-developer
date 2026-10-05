from pathlib import Path

from ai_laptop_hunter.__about__ import __version__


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


def test_cookie_fresh_identity_and_icon_flow_through_local_packaging() -> None:
    assert __version__ == "0.2.4"
    spec = Path("packaging/cookie_fresh.spec").read_text(encoding="utf-8")
    installer = Path("packaging/cookie_fresh.iss").read_text(encoding="utf-8")
    project = Path("pyproject.toml").read_text(encoding="utf-8")
    assert 'name="Cookie Fresh"' in spec
    assert 'StringStruct("ProductName", "Cookie Fresh")' in spec
    assert 'StringStruct("FileDescription", "Cookie Fresh")' in spec
    assert 'StringStruct("OriginalFilename", "Cookie Fresh.exe")' in spec
    assert 'app_version = json.loads(build_manifest.read_text(encoding="utf-8"))' in spec
    assert 'version=version_info' in spec
    assert '"resources" / "icons" / "app_icon.png"' in spec
    assert '"resources" / "icons" / "app_icon.ico"' in spec
    assert '#define AppName "Cookie Fresh"' in installer
    assert '#define AppExeName "Cookie Fresh.exe"' in installer
    assert "OutputBaseFilename=cookie-fresh-setup-{#AppVersion}-windows-x64" in installer
    assert 'name = "cookie-fresh"' in project
    assert 'cookie-fresh = "ai_laptop_hunter.presentation.main:main"' in project
    assert Path("resources/icons/app_icon.png").is_file()
    assert Path("resources/icons/app_icon.ico").is_file()
