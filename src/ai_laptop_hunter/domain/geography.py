"""Canonical owner city identities and explicitly verified OLX location routes."""

from dataclasses import dataclass

from ai_laptop_hunter.domain.errors import ConfigurationError


@dataclass(frozen=True, slots=True)
class MarketplaceCity:
    key: str
    display_name: str
    aliases: tuple[str, ...]
    olx_slug: str


# Verified through the OLX native location picker on 2026-10-03.
# Aksu is specifically in Pavlodar region; slugs are marketplace facts, not transliteration.
MARKETPLACE_CITIES = (
    MarketplaceCity("ekibastuz", "Экибастуз", ("Экибастуз", "Ekibastuz"), "ekibastuz"),
    MarketplaceCity("pavlodar", "Павлодар", ("Павлодар", "Pavlodar"), "pavlodar"),
    MarketplaceCity("aksu", "Аксу", ("Аксу", "Aksu", "aksu_5689"), "aksu_5689"),
    MarketplaceCity("astana", "Астана", ("Астана", "Astana"), "astana"),
    MarketplaceCity(
        "almaty", "Алматы", ("Алматы", "Алма-Ата", "Алмата", "Almaty", "alma-ata"), "alma-ata"
    ),
)


def _normalized_component(location_text: str) -> str:
    city = location_text.split(" - ", 1)[0].split(",", 1)[0]
    return " ".join(city.casefold().split())


_CITIES_BY_ALIAS = {
    _normalized_component(alias): city
    for city in MARKETPLACE_CITIES
    for alias in (city.key, *city.aliases)
}


def normalize_city(location_text: str | None) -> str:
    if not location_text:
        return ""
    component = _normalized_component(location_text)
    known = _CITIES_BY_ALIAS.get(component)
    return known.key if known is not None else component


def resolve_marketplace_city(owner_input: str) -> MarketplaceCity:
    """Unknown owner input fails before navigation; historical normalization stays permissive."""
    city = _CITIES_BY_ALIAS.get(_normalized_component(owner_input))
    if city is None:
        raise ConfigurationError(
            f"Город пока не поддерживается для сбора OLX: {owner_input.strip()}"
        )
    return city


def canonicalize_owner_cities(owner_cities: tuple[str, ...]) -> tuple[str, ...]:
    """Canonical display names in owner order, deduplicated by stable identity."""
    result: list[str] = []
    seen: set[str] = set()
    for owner_input in owner_cities:
        city = resolve_marketplace_city(owner_input)
        if city.key not in seen:
            seen.add(city.key)
            result.append(city.display_name)
    return tuple(result)
