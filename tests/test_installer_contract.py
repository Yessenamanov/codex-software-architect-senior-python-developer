from pathlib import Path


def test_installer_is_per_user_and_never_deletes_application_data() -> None:
    script = Path("packaging/cookie_fresh.iss").read_text(encoding="utf-8")
    normalized = script.casefold()

    assert "privilegesrequired=lowest" in normalized
    assert r"defaultdirname={%localappdata}\programs\{#appname}" in normalized
    assert r"setupiconfile=..\resources\icons\app_icon.ico" in normalized
    assert 'name: "desktopicon"' in normalized
    desktop_task = next(
        line for line in normalized.splitlines() if line.startswith('name: "desktopicon"')
    )
    assert "unchecked" not in desktop_task
    assert "[uninstalldelete]" not in normalized
    assert r"{localappdata}\ai laptop hunter" not in normalized
    install_delete = normalized.split("[installdelete]", 1)[1].split("[files]", 1)[0]
    deletions = [line for line in install_delete.splitlines() if line.startswith("type:")]
    assert all("{app}" in line or line.endswith('.lnk"') for line in deletions)
    assert r'type: files; name: "{app}\{#legacyappexename}"' in install_delete
    assert "CloseApplicationsFilter={#AppExeName},{#LegacyAppExeName}" in script
    assert "UsePreviousGroup=no" in script


def test_installer_version_flows_from_build_manifest_and_preserves_upgrade_identity() -> None:
    build = Path("scripts/build_windows.ps1").read_text(encoding="utf-8")
    installer = Path("scripts/build_installer.ps1").read_text(encoding="utf-8")
    script = Path("packaging/cookie_fresh.iss").read_text(encoding="utf-8")
    lifecycle = Path("scripts/smoke_windows_installer.py").read_text(encoding="utf-8")
    assert "from ai_laptop_hunter.__about__ import __version__" in build
    assert "app_version = $version" in build
    assert "$version = [string]$manifest.app_version" in installer
    assert '"/DAppVersion=$version"' in installer
    for field in ("AppVersion", "VersionInfoVersion"):
        assert f"{field}={{#AppVersion}}" in script
    assert '{{5E32976D-A559-4B32-89EF-D5235C6B36D7}' in script
    assert "UsePreviousAppDir=yes" in script
    assert "_verify_upgrade_marker(database)" in lifecycle
    assert "_run_upgraded_application(install_directory, database, work_root)" in lifecycle
