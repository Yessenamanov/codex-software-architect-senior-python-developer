"""Condition evidence is assertion based and does not infer diagnostics from silence."""

from __future__ import annotations

import pytest

from ai_laptop_hunter.application.condition_adapter import adapt_condition
from ai_laptop_hunter.domain.condition_evidence import ConditionEvidenceExtractor


@pytest.mark.parametrize(
    ("phrase", "signal", "polarity"),
    [
        ("экран разбит", "cracked_display", "positive"),
        ("экран не разбит", "cracked_display", "negative"),
        ("матрица треснута", "cracked_display", "positive"),
        ("матрица без трещин", "cracked_display", "negative"),
        ("ноутбук был залит", "liquid_damage", "positive"),
        ("не залит", "liquid_damage", "negative"),
        ("водой не заливался", "liquid_damage", "negative"),
        ("ноутбук не включается", "no_boot_or_no_display", "positive"),
        ("нет изображения на экране", "no_boot_or_no_display", "positive"),
        ("на запчасти", "parts_only", "positive"),
        ("для запчастей", "parts_only", "positive"),
        ("донор", "parts_only", "positive"),
        ("сломана петля", "structural_hinge_or_case_damage", "positive"),
        ("сломано крепление петли", "structural_hinge_or_case_damage", "positive"),
        ("нет клавиши", "missing_keyboard_key", "positive"),
        ("отсутствует клавиша", "missing_keyboard_key", "positive"),
        ("без зарядки", "missing_charger", "positive"),
        ("зарядного устройства нет", "missing_charger", "positive"),
        ("экран сынған", "cracked_display", "positive"),
        ("қуаттағышы жоқ", "missing_charger", "positive"),
    ],
)
def test_explicit_condition_phrase(phrase: str, signal: str, polarity: str) -> None:
    evidence = ConditionEvidenceExtractor().extract(title=phrase, description=None, ocr_text=None)
    assert any(item.signal == signal and item.polarity == polarity for item in evidence.assertions)
    projected = adapt_condition(evidence.to_json_value())
    if polarity == "negative":
        assert signal not in projected.signals


@pytest.mark.parametrize(
    "phrase", ["камера не включается", "нет подсветки клавиатуры", "перезалит", "разбитость"]
)
def test_unrelated_or_boundary_text_is_not_a_hard_defect(phrase: str) -> None:
    evidence = ConditionEvidenceExtractor().extract(title=phrase, description=None, ocr_text=None)
    assert adapt_condition(evidence.to_json_value()).signals == ()


def test_conflicting_and_ocr_only_hard_assertions_are_safe() -> None:
    extractor = ConditionEvidenceExtractor()
    conflicting = extractor.extract(
        title="экран разбит", description="экран не разбит", ocr_text=None
    )
    projection = adapt_condition(conflicting.to_json_value())
    assert projection.conflicts == ("cracked_display",)
    assert projection.signals == ()
    assert projection.confidence == "low"

    ocr = extractor.extract(title="Ноутбук", description=None, ocr_text="экран разбит")
    projection = adapt_condition(ocr.to_json_value())
    assert projection.signals == ()
    assert projection.source == "ocr_only"

    global_conflict = extractor.extract(
        title="без дефектов", description="экран разбит", ocr_text=None
    )
    projection = adapt_condition(global_conflict.to_json_value())
    assert projection.conflicts == ("cracked_display",)
    assert projection.signals == ()


def test_clean_claim_is_medium_but_silence_is_low() -> None:
    extractor = ConditionEvidenceExtractor()
    clean = adapt_condition(
        extractor.extract(
            title="Ноутбук", description="полностью исправен", ocr_text=None
        ).to_json_value()
    )
    assert clean.confidence == "medium"
    assert clean.source == "explicit_clean_seller_claim"
    assert clean.signals == ()
    assert (
        adapt_condition(
            extractor.extract(title="Ноутбук", description=None, ocr_text=None).to_json_value()
        ).confidence
        == "low"
    )
