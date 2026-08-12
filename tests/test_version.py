import re

from ai_laptop_hunter.__about__ import __version__


def test_application_version_is_release_compatible() -> None:
    assert re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", __version__)
