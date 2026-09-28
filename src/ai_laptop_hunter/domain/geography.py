"""Shared city key normalization for collector filters and market evidence."""


def normalize_city(location_text: str | None) -> str:
    if not location_text:
        return ""
    city = location_text.split(" - ", 1)[0].split(",", 1)[0]
    return " ".join(city.casefold().split())
