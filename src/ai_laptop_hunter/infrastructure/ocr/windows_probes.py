"""Hide only Paddle's two Windows tool-discovery probes during engine startup."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_PADDLE_PROBE_MODULE = "paddle.utils.cpp_extension.extension_utils"


@contextmanager
def hidden_paddle_probes() -> Iterator[None]:
    """Preserve discovery results while suppressing the probe console on Windows.

    Paddle executes these check_output calls while importing extension_utils, before
    its module-local subprocess reference can be adapted. Temporarily intercept only
    the exact commands from that module; all other calls pass through unchanged. The
    dedicated OCR process initializes one engine on one thread. Restore on every exit.
    """
    if sys.platform != "win32":
        yield
        return
    original = subprocess.check_output

    def check_output(*args: Any, **kwargs: Any) -> Any:
        command = args[0] if args else kwargs.get("args")
        caller = sys._getframe(1).f_globals.get("__name__")
        if (
            caller == _PADDLE_PROBE_MODULE
            and isinstance(command, (list, tuple))
            and tuple(command) in (("where", "nvcc"), ("where", "ccache"))
        ):
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        return original(*args, **kwargs)

    subprocess.check_output = check_output
    try:
        yield
    finally:
        subprocess.check_output = original
