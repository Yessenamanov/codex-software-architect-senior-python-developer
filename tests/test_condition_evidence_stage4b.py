"""Condition evidence is assertion based and does not infer diagnostics from silence."""

from __future__ import annotations

import pytest

from ai_laptop_hunter.application.analysis_persistence import ANALYZER_VERSION
from ai_laptop_hunter.application.condition_adapter import adapt_condition
from ai_laptop_hunter.domain.condition_evidence import (
    CONDITION_PARSER_VERSION,
    ConditionEvidenceExtractor,
)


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
        ("ноутбук не включается", "no_boot", "positive"),
        ("нет изображения на экране", "no_display", "positive"),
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


@pytest.mark.parametrize(
    ("phrase", "signal"),
    [
        ("ноутбук не на запчасти", "parts_only"),
        ("не для запчастей", "parts_only"),
        ("не донор", "parts_only"),
        ("не сломана петля", "structural_hinge_or_case_damage"),
        ("не сломано крепление петли", "structural_hinge_or_case_damage"),
        ("не слабая батарея", "weak_battery"),
        ("не плохая батарея", "weak_battery"),
        ("не сгорела плата", "severe_motherboard_or_power_fault"),
        ("не отсутствует клавиша", "missing_keyboard_key"),
        ("не без зарядки", "missing_charger"),
    ],
)
def test_locally_negated_defect_or_reserve_is_not_active(phrase: str, signal: str) -> None:
    evidence = ConditionEvidenceExtractor().extract(title=phrase, description=None, ocr_text=None)
    assert any(
        item.signal == signal and item.polarity == "negative" for item in evidence.assertions
    )
    projection = adapt_condition(evidence.to_json_value())
    assert projection.signals == ()
    assert projection.conflicts == ()


def test_boot_and_display_are_separate_assertions_with_one_policy_code() -> None:
    extractor = ConditionEvidenceExtractor()
    evidence = extractor.extract(
        title="ноутбук включается, но нет изображения на экране",
        description=None,
        ocr_text=None,
    )
    assert {(item.signal, item.polarity) for item in evidence.assertions} == {
        ("no_boot", "negative"),
        ("no_display", "positive"),
    }
    projection = adapt_condition(evidence.to_json_value())
    assert projection.signals == ("no_boot_or_no_display",)
    assert projection.conflicts == ()

    works = extractor.extract(title="ноутбук включается", description=None, ocr_text=None)
    assert adapt_condition(works.to_json_value()).signals == ()

    contradictory_boot = extractor.extract(
        title="ноутбук включается", description="ноутбук не включается", ocr_text=None
    )
    assert adapt_condition(contradictory_boot.to_json_value()).conflicts == ("no_boot",)
    assert adapt_condition(contradictory_boot.to_json_value()).signals == ()


def test_overlapping_liquid_negation_does_not_create_a_false_conflict() -> None:
    evidence = ConditionEvidenceExtractor().extract(
        title="ноутбук не залит водой", description=None, ocr_text=None
    )
    projection = adapt_condition(evidence.to_json_value())
    assert projection.signals == ()
    assert projection.conflicts == ()


@pytest.mark.parametrize(
    ("phrase", "policy_signal"),
    [
        ("корпус без дефектов, экран разбит", "cracked_display"),
        ("клавиатура без дефектов, ноутбук был залит", "liquid_damage"),
        ("клавиатура: все работает, экран разбит", "cracked_display"),
    ],
)
def test_component_clean_claim_does_not_mask_other_defect(
    phrase: str, policy_signal: str
) -> None:
    evidence = ConditionEvidenceExtractor().extract(title=phrase, description=None, ocr_text=None)
    assert not any(item.signal == "clean_global_claim" for item in evidence.assertions)
    projection = adapt_condition(evidence.to_json_value())
    assert policy_signal in projection.signals
    assert projection.conflicts == ()


def test_explicit_item_wide_clean_claim_can_conflict_with_defect() -> None:
    evidence = ConditionEvidenceExtractor().extract(
        title="ноутбук без дефектов, экран разбит", description=None, ocr_text=None
    )
    projection = adapt_condition(evidence.to_json_value())
    assert "cracked_display" in projection.conflicts
    assert "cracked_display" not in projection.signals


def test_changed_condition_semantics_have_new_versions() -> None:
    assert CONDITION_PARSER_VERSION == "condition-rules-v2"
    assert ANALYZER_VERSION == "evidence-first-v4-condition-rules-v2"
    old = {"parser_version": "condition-rules-v1", "assertions": []}
    assert adapt_condition(old).source == "pending/unparsed"
