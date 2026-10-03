import re

from ai_laptop_hunter.__about__ import __version__
from ai_laptop_hunter.build_info import current_build_info


def test_application_version_is_release_compatible() -> None:
    assert re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", __version__)


def test_final_product_candidate_version_matches_runtime_identity() -> None:
    assert __version__ == "0.2.3"
    assert current_build_info().app_version == __version__
