"""Small, deterministic condition assertions with source and rule provenance."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Literal, cast

CONDITION_PARSER_VERSION = "condition-rules-v2"
Polarity = Literal["positive", "negative"]
Source = Literal["title", "description", "ocr"]


@dataclass(frozen=True, slots=True)
class ConditionAssertion:
    signal: str
    polarity: Polarity
    source: Source
    rule_id: str


@dataclass(frozen=True, slots=True)
class ConditionEvidence:
    parser_version: str
    assertions: tuple[ConditionAssertion, ...]
    conflicts: tuple[str, ...]

    def to_json_value(self) -> dict[str, object]:
        return {
            "parser_version": self.parser_version,
            "assertions": [asdict(item) for item in self.assertions],
            "conflicts": list(self.conflicts),
        }


# Patterns are deliberately narrow. A rule must assert a laptop condition, not a
# word somewhere in a photograph, specification, or unrelated component sentence.
_RULES: tuple[tuple[str, Polarity, str, str], ...] = (
    (
        "cracked_display",
        "negative",
        "display_intact_ru",
        r"\b(?:экран|матрица|дисплей)\s+(?:не\s+(?:разбит\w*|тресну\w*)|без\s+трещин)\b",
    ),
    (
        "cracked_display",
        "negative",
        "display_intact_kz",
        r"\b(?:экран|матрица)\s+(?:сынбаған|жарылмаған)\b",
    ),
    (
        "cracked_display",
        "positive",
        "display_broken_ru",
        r"\b(?:экран|матрица|дисплей)\s+(?!(?:не|без)\b)(?:разбит\w*|тресну\w*|с\s+трещин\w*)\b",
    ),
    (
        "cracked_display",
        "positive",
        "display_broken_kz",
        r"\b(?:экран|матрица)\s+(?:сынған|жарылған)\b",
    ),
    (
        "liquid_damage",
        "negative",
        "liquid_negated_ru",
        r"\b(?:не\s+залит\w*|водой\s+не\s+залива\w*|не\s+залива\w*\s+водой)\b",
    ),
    (
        "liquid_damage",
        "positive",
        "liquid_positive_ru",
        r"\b(?:ноутбук|ноут|компьютер)\s+(?:был\s+)?залит\w*\b|\bзалит\w*\s+водой\b",
    ),
    ("liquid_damage", "positive", "liquid_positive_kz", r"\bноутбук\s+суға\s+малынған\b"),
    (
        "no_boot",
        "negative",
        "boot_works_ru",
        r"\b(?:ноутбук|ноут|компьютер)\s+(?:включается|запускается|работает)\b",
    ),
    (
        "no_boot",
        "positive",
        "no_boot_ru",
        r"\b(?:ноутбук|ноут|компьютер)\s+не\s+(?:включается|запускается)\b",
    ),
    ("no_display", "positive", "no_display_ru", r"\bнет\s+изображения\s+на\s+экране\b"),
    ("no_boot", "positive", "no_boot_kz", r"\bноутбук\s+қосылмайды\b"),
    (
        "severe_motherboard_or_power_fault",
        "positive",
        "board_fault_ru",
        r"\b(?:сгорела|неисправна|мертвая)\s+(?:материнская\s+плата|плата)\b|\bнеисправна\s+цепь\s+питания\b",
    ),
    ("parts_only", "positive", "parts_ru", r"\b(?:на\s+запчасти|для\s+запчастей|донор)\b"),
    ("parts_only", "positive", "parts_kz", r"\bбөлшектерге\s+арналған\b"),
    (
        "structural_hinge_or_case_damage",
        "positive",
        "hinge_ru",
        r"\bсломана?\s+петля\b|\bсломано\s+крепление\s+петли\b",
    ),
    (
        "missing_keyboard_key",
        "positive",
        "key_missing_ru",
        r"\b(?:нет|отсутствует)\s+клавиш(?:а|и)\b",
    ),
    (
        "missing_charger",
        "negative",
        "charger_not_missing_ru",
        r"\bне\s+без\s+зарядки\b",
    ),
    (
        "missing_charger",
        "positive",
        "charger_missing_ru",
        r"\b(?:без\s+зарядки|зарядного\s+устройства\s+нет|нет\s+зарядного\s+устройства)\b",
    ),
    ("missing_charger", "positive", "charger_missing_kz", r"\bқуаттағышы\s+жоқ\b"),
    (
        "weak_battery",
        "positive",
        "battery_weak_ru",
        r"\b(?:слабая|плохая|не\s+держит)\s+(?:батарея|аккумулятор|заряд)\b",
    ),
    ("cosmetic_wear", "positive", "wear_ru", r"\b(?:потертости|царапины)\s+на\s+корпусе\b"),
    (
        "clean_global_claim",
        "positive",
        "clean_works_ru",
        r"\b(?:полностью\s+исправен|все\s+работает)\b",
    ),
    ("clean_global_claim", "positive", "clean_no_defects_ru", r"\bбез\s+дефектов\b"),
    ("clean_global_claim", "positive", "clean_kz", r"\bбарлығы\s+жұмыс\s+істейді\b"),
)
_COMPILED = tuple(
    (signal, polarity, rule_id, re.compile(pattern, re.IGNORECASE))
    for signal, polarity, rule_id, pattern in _RULES
)
_PREFIX_NEGATABLE_RULES = frozenset(
    {
        "display_broken_ru",
        "board_fault_ru",
        "parts_ru",
        "hinge_ru",
        "key_missing_ru",
        "battery_weak_ru",
        "wear_ru",
        "clean_works_ru",
    }
)
_LOCAL_NEGATION = re.compile(r"\bне\s+$")
_GLOBAL_SUBJECT = re.compile(r"\b(?:ноутбук|ноут|компьютер)$")


def _global_clean_scope(text: str, start: int) -> bool:
    """Reject component-scoped 'без дефектов' while retaining item-wide claims."""
    clause_prefix = re.split(r"[.!?;,]", text[:start])[-1].strip()
    return not clause_prefix or _GLOBAL_SUBJECT.search(clause_prefix) is not None


def _overlaps(left: tuple[int, int], right: tuple[int, int]) -> bool:
    return left[0] < right[1] and right[0] < left[1]


class ConditionEvidenceExtractor:
    def extract(
        self, *, title: str, description: str | None, ocr_text: str | None
    ) -> ConditionEvidence:
        found: list[ConditionAssertion] = []
        for source, raw in (("title", title), ("description", description), ("ocr", ocr_text)):
            if not raw:
                continue
            text = " ".join(raw.casefold().replace("ё", "е").split())
            negative_spans: dict[str, list[tuple[int, int]]] = {}
            for signal, polarity, _rule_id, pattern in _COMPILED:
                if polarity == "negative":
                    negative_spans.setdefault(signal, []).extend(
                        match.span() for match in pattern.finditer(text)
                    )
            for signal, polarity, rule_id, pattern in _COMPILED:
                for match in pattern.finditer(text):
                    if signal == "clean_global_claim" and not _global_clean_scope(
                        text, match.start()
                    ):
                        continue
                    if polarity == "positive" and any(
                        _overlaps(match.span(), span) for span in negative_spans.get(signal, ())
                    ):
                        continue
                    assertion_polarity = polarity
                    assertion_rule_id = rule_id
                    if rule_id in _PREFIX_NEGATABLE_RULES and _LOCAL_NEGATION.search(
                        text[: match.start()]
                    ):
                        assertion_polarity = "negative"
                        assertion_rule_id = f"{rule_id}_locally_negated"
                    assertion = ConditionAssertion(
                        signal, assertion_polarity, cast(Source, source), assertion_rule_id
                    )
                    if assertion not in found:
                        found.append(assertion)
        polarities: dict[str, set[Polarity]] = {}
        for item in found:
            polarities.setdefault(item.signal, set()).add(item.polarity)
        conflicts = {signal for signal, values in polarities.items() if len(values) > 1}
        if any(item.rule_id == "clean_no_defects_ru" for item in found):
            conflicts.update(
                item.signal
                for item in found
                if item.polarity == "positive" and item.signal != "clean_global_claim"
            )
        return ConditionEvidence(
            CONDITION_PARSER_VERSION,
            tuple(found),
            tuple(sorted(conflicts)),
        )
