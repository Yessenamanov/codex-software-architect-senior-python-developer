"""Curated knowledge-base entities; no facts are inferred from listing text."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LaptopKnowledge:
    """One developer-curated laptop family or model record."""

    manufacturer: str
    product_line: str
    model: str
    aliases: tuple[str, ...]
    source_urls: tuple[str, ...]
    liquidity_label: str | None


@dataclass(frozen=True, slots=True)
class KnowledgeBase:
    """An immutable, versioned collection of curated laptop records."""

    schema_version: str
    records: tuple[LaptopKnowledge, ...]

    def find_in_text(self, text: str) -> LaptopKnowledge | None:
        """Return one unambiguous curated match; ambiguous or absent evidence stays unknown."""
        normalized_text = _normalize(text)
        matches = [
            record
            for record in self.records
            if any(_normalize(alias) in normalized_text for alias in record.aliases)
        ]
        return matches[0] if len(matches) == 1 else None


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())
