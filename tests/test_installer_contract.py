from pathlib import Path


def test_installer_is_per_user_and_never_deletes_application_data() -> None:
    script = Path("packaging/ai_laptop_hunter.iss").read_text(encoding="utf-8")
    normalized = script.casefold()

    assert "privilegesrequired=lowest" in normalized
    assert r"defaultdirname={localappdata}\programs\{#appname}" in normalized
    assert "[uninstalldelete]" not in normalized
    assert r"{localappdata}\ai laptop hunter" not in normalized
    install_delete = normalized.split("[installdelete]", 1)[1].split("[files]", 1)[0]
    assert all("{app}" in line for line in install_delete.splitlines() if line.startswith("type:"))
