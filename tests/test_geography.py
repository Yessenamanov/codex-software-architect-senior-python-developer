"""Explicit verified OLX routes remain distinct from canonical owner identity."""

import pytest

from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.geography import (
    canonicalize_owner_cities,
    normalize_city,
    resolve_marketplace_city,
)


@pytest.mark.parametrize("alias", ["Алматы", "Алма-Ата", "Алмата", "  АЛМАТЫ ", "almaty"])
def test_almaty_aliases_share_one_city(alias: str) -> None:
    city = resolve_marketplace_city(alias)
    assert (city.key, city.display_name, city.olx_slug) == ("almaty", "Алматы", "alma-ata")
    assert normalize_city(alias) == "almaty"
    assert normalize_city("Алматы, Бостандыкский район") == city.key


@pytest.mark.parametrize("display,key,slug", [
    ("Экибастуз", "ekibastuz", "ekibastuz"),
    ("Павлодар", "pavlodar", "pavlodar"),
    ("Аксу", "aksu", "aksu_5689"),
    ("Астана", "astana", "astana"),
    ("Алматы", "almaty", "alma-ata"),
])
def test_verified_marketplace_city_routes(display: str, key: str, slug: str) -> None:
    city = resolve_marketplace_city(display)
    assert (city.key, city.olx_slug) == (key, slug)
    assert normalize_city(display + " - Сегодня") == key


def test_canonical_owner_cities_preserve_order_and_deduplicate() -> None:
    assert canonicalize_owner_cities(("Алмата", "Алматы", "Астана", "АЛМА-АТА")) == (
        "Алматы", "Астана",
    )


def test_unknown_history_stays_unknown_and_owner_route_fails_closed() -> None:
    assert normalize_city("  Неизвестный Город, район ") == "неизвестный город"
    with pytest.raises(ConfigurationError, match="Город пока не поддерживается"):
        resolve_marketplace_city("Неизвестный Город")
