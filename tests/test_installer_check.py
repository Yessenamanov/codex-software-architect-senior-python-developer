from pathlib import Path

from scripts.check_installer import installer_errors


def test_installer_check_requires_versioned_nontrivial_pe(tmp_path: Path) -> None:
    installer = tmp_path / "ai-laptop-hunter-setup-0.1.0-windows-x64.exe"
    installer.write_bytes(b"MZ" + b"\0" * (1024 * 1024))

    assert installer_errors(installer, "0.1.0") == ()

    wrong_name = tmp_path / "setup.exe"
    wrong_name.write_bytes(b"not-pe")
    errors = installer_errors(wrong_name, "invalid")
    assert "unexpected installer filename: setup.exe" in errors
    assert "invalid application version: invalid" in errors
    assert "installer is not a Windows PE executable" in errors
