import subprocess
import sys
from types import ModuleType
from typing import Any

import pytest

from ai_laptop_hunter.infrastructure.ocr.windows_probes import hidden_paddle_probes


def _probe_module(name: str = "paddle.utils.cpp_extension.extension_utils") -> ModuleType:
    module = ModuleType(name)
    exec(
        "import subprocess\n"
        "def probe(command, **kwargs):\n"
        "    return subprocess.check_output(command, **kwargs)\n",
        module.__dict__,
    )
    return module


@pytest.mark.parametrize("tool", ["nvcc", "ccache"])
def test_only_exact_paddle_windows_probes_are_hidden(
    monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    calls: list[tuple[object, dict[str, Any]]] = []

    def original(command: object, **kwargs: Any) -> bytes:
        calls.append((command, kwargs))
        return b"C:\\tools\\tool.exe\r\n"

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(subprocess, "check_output", original)
    module = _probe_module()
    with hidden_paddle_probes():
        output = module.probe(["where", tool], stderr=subprocess.DEVNULL, creationflags=0x200)
        assert output == b"C:\\tools\\tool.exe\r\n"
        assert calls[-1][1] == {"stderr": subprocess.DEVNULL, "creationflags": 0x08000200}
        # Same command outside Paddle, other tools, and shell strings are unaffected.
        _probe_module("other_dependency").probe(["where", tool])
        assert calls[-1][1] == {}
        module.probe(["where", "hipcc"])
        assert calls[-1][1] == {}
        module.probe("where " + tool)
        assert calls[-1][1] == {}
    assert id(subprocess.check_output) == id(original)


def test_non_windows_does_not_patch_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    original = subprocess.check_output
    with hidden_paddle_probes():
        assert subprocess.check_output is original
    assert subprocess.check_output is original


def test_probe_error_and_restoration_are_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    error = subprocess.CalledProcessError(1, ["where", "ccache"], output=b"not found")

    def original(*args: Any, **kwargs: Any) -> bytes:
        raise error

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(subprocess, "check_output", original)
    with pytest.raises(subprocess.CalledProcessError) as captured, hidden_paddle_probes():
        _probe_module().probe(["where", "ccache"])
    assert captured.value is error
    assert captured.value.output == b"not found"
    assert subprocess.check_output is original


def test_factory_hides_import_and_lazy_engine_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    from ai_laptop_hunter.infrastructure.ocr import paddle

    flags: list[int] = []
    probes = _probe_module()

    def original(*args: Any, **kwargs: Any) -> bytes:
        flags.append(kwargs.get("creationflags", 0))
        return b""

    class Engine:
        def __init__(self, **kwargs: object) -> None:
            probes.probe(["where", "ccache"])

    def import_paddleocr(name: str) -> ModuleType:
        assert name == "paddleocr"
        probes.probe(["where", "nvcc"])
        module = ModuleType(name)
        module.PaddleOCR = Engine  # type: ignore[attr-defined]
        return module

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(subprocess, "check_output", original)
    monkeypatch.setattr(paddle, "import_module", import_paddleocr)
    paddle.create_local_paddle_ocr(language="en", device="cpu")
    assert flags == [0x08000000, 0x08000000]
    assert subprocess.check_output is original


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows where semantics")
@pytest.mark.parametrize("tool", ["nvcc", "ccache"])
def test_real_where_keeps_exit_code_and_output(tool: str) -> None:
    command = ["where", tool]
    expected = subprocess.run(command, capture_output=True, check=False)
    with hidden_paddle_probes():
        try:
            actual = _probe_module().probe(command, stderr=subprocess.PIPE)
        except subprocess.CalledProcessError as error:
            assert error.returncode == expected.returncode
            assert error.output == expected.stdout
            # Windows may localize diagnostics differently without an inherited
            # console. Availability, stdout and failure propagation are unchanged.
            assert error.stderr and expected.stderr
        else:
            assert expected.returncode == 0
            assert actual == expected.stdout
