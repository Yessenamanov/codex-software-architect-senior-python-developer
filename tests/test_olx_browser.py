from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.infrastructure.olx.browser import extract_listing_id


def test_extract_listing_id_from_verified_olx_url_shape() -> None:
    listing_id = extract_listing_id(
        "https://www.olx.kz/d/obyavlenie/example-IDr2J0M.html"
    )

    assert listing_id == "r2J0M"


def test_extract_listing_id_rejects_unrecognised_url() -> None:
    try:
        extract_listing_id("https://www.olx.kz/elektronika/")
    except SourceContractError:
        pass
    else:
        raise AssertionError("An unrecognised OLX URL must be rejected")
