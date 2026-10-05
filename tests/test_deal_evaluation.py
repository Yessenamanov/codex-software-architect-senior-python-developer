"""Stage 3 deterministic deal evaluation, without persistence or UI wiring."""

import json
from dataclasses import fields, replace
from pathlib import Path
from typing import Any, cast

import pytest

from ai_laptop_hunter.application.deal_evaluation_refresh import _evaluate_candidate_batch
from ai_laptop_hunter.domain.deal_evaluation import (
    Confidence,
    DealCandidate,
    DealEvaluation,
    evaluate_deal_batch,
)
from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.hardware import HardwareCatalog, LaptopFamily
from ai_laptop_hunter.domain.market_evidence import MarketHardware
from ai_laptop_hunter.domain.owner_policy import OwnerPolicyResult, evaluate_owner_policy
from ai_laptop_hunter.domain.quick_sale import QuickSaleEstimate
from ai_laptop_hunter.domain.sellers import SellerEligibility
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog

ROOT = Path(__file__).parents[1]
POLICY = load_deal_policy(ROOT / "resources" / "deal_policy.v1.json")
CATALOG = load_hardware_catalog(ROOT / "resources" / "hardware_catalog.v1.json")


def _estimate(low: int, base: int, high: int, confidence: str = "high") -> QuickSaleEstimate:
    return QuickSaleEstimate(
        quick_sale_low=low,
        quick_sale_base=base,
        quick_sale_high=high,
        comparator_level="A",
        physical_comparable_count=8,
        effective_sample_size=8.0,
        excluded_outlier_count=0,
        market_confidence=cast(Confidence, confidence),
        q50=base,
        q80=high,
        price_spread_ratio=0.1,
        comparable_listing_ids=(),
        level_counts=(),
        coverage_limited=False,
        coverage_reasons=(),
        exclusion_counts=(),
    )


def _catalog(prior: str = "fast", *, ambiguous: bool = False) -> HardwareCatalog:
    family = LaptopFamily("Lenovo", "ThinkPad T480", "business", prior, "high", (), "")
    families = (family, replace(family, brand="Other")) if ambiguous else (family,)
    return replace(CATALOG, laptop_families=families)


def _candidate(
    listing_id: str = "one",
    *,
    margin_low: int = 15_000,
    margin_base: int = 25_000,
    margin_high: int = 35_000,
    **changes: Any,
) -> DealCandidate:
    asking = 100_000
    baseline = POLICY.profile.costs.baseline_refurbishment_kzt
    candidate = DealCandidate(
        listing_id=listing_id,
        asking_price_minor=asking,
        quick_sale_estimate=_estimate(
            asking + baseline + margin_low,
            asking + baseline + margin_base,
            asking + baseline + margin_high,
        ),
        hardware=MarketHardware(
            cpu="Intel Core i5-8250U",
            gpu_kind="integrated",
            ram_gb=8,
            ssd_gb=256,
            brand="Lenovo",
            family="ThinkPad T480",
            exact_model_key="t480",
        ),
        seller_eligibility=SellerEligibility.ELIGIBLE,
        condition_confidence="high",
        seller_risk="low",
        is_gaming=False,
    )
    if changes.get("is_gaming") is True and "hardware" not in changes:
        changes["hardware"] = replace(candidate.hardware, family=None, device_class="gaming")
    return replace(candidate, **changes)


def _evaluate(candidate: DealCandidate, catalog: HardwareCatalog | None = None) -> DealEvaluation:
    return evaluate_deal_batch((candidate,), POLICY, catalog or _catalog())[0]


def test_baseline_range_and_explanation_are_immutable() -> None:
    result = _evaluate(_candidate())
    assert result.band == "hot"
    assert result.policy_schema_version == "deal_policy.v1"
    assert result.baseline_reserve_minor == 10_000
    assert result.all_in_cost_minor == 110_000
    assert (result.margin_low_minor, result.margin_base_minor, result.margin_high_minor) == (
        15_000,
        25_000,
        35_000,
    )
    with pytest.raises(AttributeError):
        result.band = "bad"  # type: ignore[misc]


@pytest.mark.parametrize(
    "signals, gaming, repair, charger, risk, codes",
    [
        (
            ("generic_minor_repair_uncertainty",),
            False,
            5_000,
            0,
            "medium",
            ("generic_minor_repair_uncertainty",),
        ),
        (
            ("missing_keyboard_key", "missing_keyboard_key"),
            False,
            5_000,
            0,
            "high",
            ("missing_keyboard_key",),
        ),
        (
            ("structural_hinge_or_case_damage",),
            False,
            10_000,
            0,
            "high",
            ("structural_hinge_or_case_damage",),
        ),
        (
            ("missing_keyboard_key", "structural_hinge_or_case_damage"),
            False,
            10_000,
            0,
            "high",
            ("missing_keyboard_key", "structural_hinge_or_case_damage"),
        ),
        (("weak_battery_non_gaming",), False, 5_000, 0, "medium", ("weak_battery_non_gaming",)),
        (("weak_battery_gaming_unless_severe",), True, 0, 0, "low", ()),
        (("weak_battery_non_gaming",), True, 0, 0, "low", ()),
        (("cosmetic_wear", "ordinary_age_wear"), False, 0, 0, "low", ()),
        (
            ("missing_charger_non_gaming",),
            False,
            0,
            5_000,
            "medium",
            ("missing_charger_non_gaming",),
        ),
        (("missing_charger_gaming",), True, 0, 10_000, "medium", ("missing_charger_gaming",)),
    ],
)
def test_policy_reserves(
    signals: tuple[str, ...],
    gaming: bool,
    repair: int,
    charger: int,
    risk: str,
    codes: tuple[str, ...],
) -> None:
    result = _evaluate(_candidate(condition_signals=signals, is_gaming=gaming))
    assert result.unit_repair_reserve_minor == repair
    assert result.charger_accessory_reserve_minor == charger
    assert result.condition_risk == risk
    assert result.applied_reserve_reason_codes == codes
    assert result.all_in_cost_minor == 110_000 + repair + charger


def test_charger_is_outside_repair_cap_and_known_cost_overrides_fallback() -> None:
    result = _evaluate(
        _candidate(
            condition_signals=(
                "missing_keyboard_key",
                "structural_hinge_or_case_damage",
                "missing_charger_gaming",
            ),
            is_gaming=True,
            known_charger_cost_minor=12_000,
            known_extra_costs_minor=3_000,
        )
    )
    assert (result.unit_repair_reserve_minor, result.charger_accessory_reserve_minor) == (
        10_000,
        12_000,
    )
    assert result.known_extra_costs_minor == 3_000
    assert result.all_in_cost_minor == 135_000
    assert result.margin_base_minor == 0


def test_known_non_gaming_charger_cost_is_used_once() -> None:
    result = _evaluate(
        _candidate(
            condition_signals=("missing_charger_non_gaming",),
            known_charger_cost_minor=7_000,
        )
    )
    assert result.charger_accessory_reserve_minor == 7_000
    assert result.all_in_cost_minor == 117_000


@pytest.mark.parametrize("device_class", [None, "unknown"])
def test_unknown_class_does_not_guess_weak_battery_reserve(device_class: str | None) -> None:
    hardware = replace(_candidate().hardware, family=None, device_class=device_class)
    result = _evaluate(
        _candidate(
            hardware=hardware,
            is_gaming=None,
            condition_signals=("weak_battery_non_gaming",),
        )
    )
    assert result.is_gaming is None
    assert result.unit_repair_reserve_minor is None
    assert result.all_in_cost_minor is None
    assert result.margin_base_minor is None and result.band == "ordinary"
    assert "gaming_status_unknown_for_weak_battery" in result.unknown_reasons


@pytest.mark.parametrize("device_class", [None, "unknown"])
def test_unknown_class_does_not_guess_charger_fallback(device_class: str | None) -> None:
    hardware = replace(_candidate().hardware, family=None, device_class=device_class)
    result = _evaluate(
        _candidate(
            hardware=hardware,
            is_gaming=None,
            condition_signals=("missing_charger_gaming",),
        )
    )
    assert result.is_gaming is None
    assert result.charger_accessory_reserve_minor is None
    assert result.all_in_cost_minor is None and result.margin_base_minor is None
    assert "gaming_status_unknown_for_missing_charger" in result.unknown_reasons


def test_known_charger_cost_can_be_used_with_unknown_class() -> None:
    hardware = replace(_candidate().hardware, family=None)
    result = _evaluate(
        _candidate(
            hardware=hardware,
            is_gaming=None,
            condition_signals=("missing_charger_non_gaming",),
            known_charger_cost_minor=7_000,
        )
    )
    assert result.is_gaming is None
    assert result.charger_accessory_reserve_minor == 7_000
    assert result.all_in_cost_minor == 117_000
    assert result.applied_reserve_reason_codes == ("missing_charger_known_cost_class_unknown",)


def test_confirmed_device_class_or_family_resolves_gaming_status() -> None:
    gaming_hardware = replace(_candidate().hardware, family=None, device_class="gaming")
    gaming = _evaluate(
        _candidate(
            hardware=gaming_hardware,
            is_gaming=None,
            condition_signals=("missing_charger_gaming",),
        )
    )
    non_gaming = _evaluate(
        _candidate(
            is_gaming=None,
            condition_signals=("weak_battery_non_gaming",),
        )
    )
    assert gaming.is_gaming is True and gaming.charger_accessory_reserve_minor == 10_000
    assert non_gaming.is_gaming is False and non_gaming.unit_repair_reserve_minor == 5_000


def test_explicit_gaming_state_cannot_override_confirmed_family() -> None:
    with pytest.raises(ValueError, match="conflicts"):
        _evaluate(_candidate(is_gaming=True, hardware=_candidate().hardware))


def test_hard_reject_remains_bad_when_class_dependent_cost_is_unknown() -> None:
    hardware = replace(_candidate().hardware, family=None)
    result = _evaluate(
        _candidate(
            hardware=hardware,
            is_gaming=None,
            condition_signals=("liquid_damage", "missing_charger_gaming"),
        )
    )
    assert result.margin_base_minor is None
    assert result.band == "bad"


@pytest.mark.parametrize("signal", POLICY.condition_policy.hard_reject)
def test_all_hard_reject_categories_beat_large_margin(signal: str) -> None:
    result = _evaluate(
        _candidate(
            margin_low=100_000,
            margin_base=110_000,
            margin_high=120_000,
            condition_signals=(signal,),
        )
    )
    assert result.band == "bad"
    assert result.hard_reject_reasons == (signal,)


def test_explicit_no_name_brand_is_case_insensitive() -> None:
    candidate = _candidate(hardware=replace(_candidate().hardware, brand="hydra"))
    result = _evaluate(candidate)
    assert result.band == "bad"
    assert result.hard_reject_reasons == ("explicit_no_name_brand",)


@pytest.mark.parametrize(
    "eligibility", [SellerEligibility.FILTERED_BLACKLIST, SellerEligibility.FILTERED_COMMERCIAL]
)
def test_filtered_seller_is_ineligible_before_economics(eligibility: SellerEligibility) -> None:
    result = _evaluate(
        _candidate(seller_eligibility=eligibility, condition_signals=("cracked_display",))
    )
    assert result.eligible is False and result.band is None
    assert result.exclusion_reason == eligibility.value
    assert result.all_in_cost_minor is None and result.hard_reject_reasons == ()
    assert result.stronger_candidate_count is None


def test_filtered_seller_skips_condition_and_economics_validation() -> None:
    base = _candidate()
    candidate = replace(
        base,
        seller_eligibility=SellerEligibility.FILTERED_BLACKLIST,
        asking_price_minor=-1,
        quick_sale_estimate=cast(QuickSaleEstimate, object()),
        known_extra_costs_minor=-1,
        known_charger_cost_minor=-1,
        condition_signals=("unrecognized_condition",),
        is_gaming=cast(bool | None, "invalid"),
        hardware=replace(base.hardware, device_class="gaming"),
    )
    result = _evaluate(candidate)
    assert result.eligible is False and result.band is None
    assert result.all_in_cost_minor is None and result.hard_reject_reasons == ()
    assert result.asking_price_minor is None and result.quick_sale_base_minor is None


def test_missing_market_or_asking_price_propagates_unknown() -> None:
    no_market = _evaluate(_candidate(quick_sale_estimate=None))
    no_asking = _evaluate(_candidate(asking_price_minor=None))
    assert no_market.band == no_asking.band == "ordinary"
    assert no_market.margin_base_minor is None and no_market.all_in_cost_minor == 110_000
    assert no_market.final_confidence is None
    assert no_market.unknown_reasons == ("quick_sale_estimate_unknown",)
    assert no_asking.margin_base_minor is None and no_asking.all_in_cost_minor is None
    assert "asking_price_unknown" in no_asking.unknown_reasons


@pytest.mark.parametrize(
    "hardware, expected",
    [
        (
            MarketHardware(
                exact_model_key="known", cpu="cpu", gpu_kind="integrated", ram_gb=8, ssd_gb=256
            ),
            "high",
        ),
        (MarketHardware(cpu="cpu", gpu_kind="discrete", ram_gb=8), "medium"),
        (MarketHardware(cpu="cpu", gpu_kind="integrated", ssd_gb=256), "medium"),
        (MarketHardware(cpu="cpu", gpu_kind="unknown", ram_gb=8, ssd_gb=256), "low"),
        (MarketHardware(cpu="cpu", gpu_kind="integrated"), "low"),
    ],
)
def test_evidence_confidence_boundaries(hardware: MarketHardware, expected: str) -> None:
    assert _evaluate(_candidate(hardware=hardware)).evidence_confidence == expected


def test_missing_hardware_has_explicit_unknown_reason_codes() -> None:
    result = _evaluate(_candidate(hardware=MarketHardware()))
    assert set(result.unknown_reasons) == {
        "liquidity_family_unknown_or_ambiguous",
        "model_or_family_unknown",
        "cpu_unknown",
        "gpu_state_unknown",
        "ram_unknown",
        "ssd_unknown",
    }


@pytest.mark.parametrize(
    "market,evidence,condition,expected",
    [
        ("high", "high", "high", "high"),
        ("medium", "high", "high", "medium"),
        ("high", "medium", "high", "medium"),
        ("high", "high", "low", "low"),
    ],
)
def test_final_confidence_is_minimum(
    market: str, evidence: str, condition: str, expected: str
) -> None:
    hardware = _candidate().hardware
    if evidence == "medium":
        hardware = replace(hardware, ssd_gb=None)
    candidate = _candidate(
        quick_sale_estimate=_estimate(125_000, 135_000, 145_000, market),
        hardware=hardware,
        condition_confidence=condition,
    )
    assert _evaluate(candidate).final_confidence == expected


@pytest.mark.parametrize("prior", ["fast", "normal", "unknown", "slow"])
def test_liquidity_uses_only_unambiguous_family_prior(prior: str) -> None:
    result = _evaluate(_candidate(), _catalog(prior))
    assert result.liquidity == prior
    assert result.liquidity_source == "family_prior"


def test_unknown_or_ambiguous_family_has_unknown_liquidity() -> None:
    hardware = replace(_candidate().hardware, brand=None)
    ambiguous = _evaluate(_candidate(hardware=hardware), _catalog(ambiguous=True))
    unknown = _evaluate(_candidate(hardware=replace(hardware, family="not known")))
    assert ambiguous.liquidity == unknown.liquidity == "unknown"
    assert ambiguous.liquidity_source == unknown.liquidity_source == "unknown"


def test_disappearance_and_market_coverage_do_not_change_liquidity() -> None:
    base = _candidate()
    assert base.quick_sale_estimate is not None
    changed = replace(
        base,
        quick_sale_estimate=replace(
            base.quick_sale_estimate,
            coverage_limited=True,
            coverage_reasons=("disappearance_observed",),
        ),
    )
    assert _evaluate(base).liquidity == _evaluate(changed).liquidity == "fast"


@pytest.mark.parametrize(
    "low,base,high,confidence,prior,expected",
    [
        (-20_000, -10_000, -1, "low", "fast", "bad"),
        (-10_000, 0, 10_000, "high", "fast", "bad"),
        (-10_000, -1, 10_000, "medium", "fast", "bad"),
        (-10_000, 0, 10_000, "low", "fast", "ordinary"),
        (15_000, 25_000, 35_000, "high", "fast", "hot"),
        (14_999, 25_000, 35_000, "high", "fast", "potential"),
        (15_000, 24_999, 35_000, "high", "fast", "potential"),
        (15_000, 30_000, 35_000, "high", "normal", "hot"),
        (15_000, 29_999, 35_000, "high", "normal", "potential"),
        (0, 15_000, 20_000, "high", "normal", "potential"),
        (0, 25_000, 35_000, "low", "fast", "potential"),
        (0, 7_999, 10_000, "high", "fast", "ordinary"),
        (0, 7_999, 10_000, "high", "slow", "bad"),
    ],
)
def test_band_boundaries(
    low: int, base: int, high: int, confidence: str, prior: str, expected: str
) -> None:
    result = _evaluate(
        _candidate(
            margin_low=low, margin_base=base, margin_high=high, condition_confidence=confidence
        ),
        _catalog(prior),
    )
    assert result.band == expected


@pytest.mark.parametrize(
    "change", [{"condition_signals": ("missing_keyboard_key",)}, {"seller_risk": "high"}]
)
def test_high_risk_blocks_hot(change: dict[str, Any]) -> None:
    result = _evaluate(
        _candidate(margin_low=30_000, margin_base=40_000, margin_high=50_000, **change)
    )
    assert result.band == "potential"


def test_scarcity_is_batch_derived_and_excludes_self() -> None:
    marginal = _candidate("marginal", margin_low=0, margin_base=8_000, margin_high=10_000)
    stronger = _candidate("stronger", margin_low=0, margin_base=15_000, margin_high=20_000)
    two = evaluate_deal_batch(
        (marginal, stronger, replace(stronger, listing_id="stronger-2")), POLICY, _catalog()
    )
    three = evaluate_deal_batch(
        (
            *[
                replace(item, listing_id=f"s-{n}")
                for n, item in enumerate((stronger, stronger, stronger))
            ],
            marginal,
        ),
        POLICY,
        _catalog(),
    )
    assert two[0].stronger_candidate_count == 2 and two[0].band == "potential"
    assert two[1].stronger_candidate_count == 1
    assert three[-1].stronger_candidate_count == 3 and three[-1].band == "ordinary"
    assert {result.listing_id: result for result in three} == {
        result.listing_id: result
        for result in evaluate_deal_batch(
            tuple(
                reversed((marginal, *[replace(stronger, listing_id=f"s-{n}") for n in range(3)]))
            ),
            POLICY,
            _catalog(),
        )
    }


def test_filtered_candidates_do_not_count_as_stronger() -> None:
    marginal = _candidate("marginal", margin_low=0, margin_base=8_000, margin_high=10_000)
    filtered = _candidate("filtered", seller_eligibility=SellerEligibility.FILTERED_BLACKLIST)
    result = evaluate_deal_batch((marginal, filtered), POLICY, _catalog())
    assert result[0].stronger_candidate_count == 0 and result[0].band == "potential"


def test_hard_rejects_do_not_count_as_stronger_alternatives() -> None:
    marginal = _candidate("marginal", margin_low=0, margin_base=8_000, margin_high=10_000)
    rejected = tuple(
        _candidate(
            f"rejected-{index}",
            margin_low=100_000,
            margin_base=110_000,
            margin_high=120_000,
            condition_signals=("cracked_display",),
        )
        for index in range(3)
    )
    results = evaluate_deal_batch((marginal, *rejected), POLICY, _catalog())
    assert results[0].stronger_candidate_count == 0
    assert results[0].band == "potential"
    assert all(result.band == "bad" for result in results[1:])


def test_owner_rejected_intel_mac_does_not_suppress_scarcity_candidate() -> None:
    marginal = _candidate("marginal", margin_low=0, margin_base=8_000, margin_high=10_000)
    stronger = _candidate("stronger", margin_low=0, margin_base=15_000, margin_high=20_000)
    mac = replace(
        stronger,
        listing_id="intel-mac",
        hardware=replace(
            stronger.hardware,
            brand="Apple",
            family="MacBook Pro",
            exact_model_key="macbook-pro",
            cpu="Intel Core i5-8250U",
        ),
    )
    mac_catalog = replace(
        _catalog(),
        laptop_families=(
            *_catalog().laptop_families,
            LaptopFamily("Apple", "MacBook Pro", "business", "fast", "high", (), ""),
        ),
    )
    rejected_policy = evaluate_owner_policy(mac.hardware, mac_catalog)
    assert rejected_policy == OwnerPolicyResult(
        "1", "rejected", "pre_m1_mac", "Правило владельца: Mac до M1 неинтересен"
    )
    candidates = (mac, stronger, replace(stronger, listing_id="stronger-2"), marginal)
    counted_together = evaluate_deal_batch(candidates, POLICY, mac_catalog)
    assert counted_together[-1].stronger_candidate_count == 3
    assert counted_together[-1].band == "ordinary"

    results = _evaluate_candidate_batch(
        candidates,
        {"intel-mac": rejected_policy},
        POLICY,
        mac_catalog,
    )

    assert tuple(result.listing_id for result in results) == tuple(
        candidate.listing_id for candidate in candidates
    )
    assert results[-1].stronger_candidate_count == 2
    assert results[-1].band == "potential"
    assert results[0].band == "bad"
    assert results[0].margin_base_minor is not None and results[0].margin_base_minor > 0
    assert results[0].stronger_candidate_count is None
    assert "owner_pre_m1_mac" in results[0].hard_reject_reasons


def test_labels_and_previous_bands_are_not_evaluator_inputs() -> None:
    names = {field.name for field in fields(DealCandidate)}
    assert not names & {"rating", "human_label", "system_band", "previous_band"}


def test_loaded_policy_values_change_cost_and_hot_threshold(tmp_path: Path) -> None:
    data = json.loads((ROOT / "resources" / "deal_policy.v1.json").read_text(encoding="utf-8"))
    data["profile"]["costs_kzt"]["baseline_refurbishment"] += 1_000
    data["profile"]["costs_kzt"]["conditional_minor_repair_unit"] += 1_000
    data["decision_policy"]["bands"]["hot"]["liquidity_condition"] = (
        "fast OR (normal AND margin_base>=35000)"
    )
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    changed_policy = load_deal_policy(path)
    candidate = _candidate(
        margin_low=20_000,
        margin_base=34_000,
        margin_high=40_000,
        condition_signals=("generic_minor_repair_uncertainty",),
    )
    result = evaluate_deal_batch((candidate,), changed_policy, _catalog("normal"))[0]
    assert result.baseline_reserve_minor == 11_000
    assert result.unit_repair_reserve_minor == 6_000
    assert result.margin_base_minor == 27_000
    assert result.band == "potential"
    normal_hot = _candidate(margin_low=20_000, margin_base=34_000, margin_high=40_000)
    assert evaluate_deal_batch((normal_hot,), changed_policy, _catalog("normal"))[0].band == (
        "potential"
    )


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("bands", "bad", {"any": ["hard_reject"]}),
        ("scarcity_rule", "stronger_candidate_definition", "margin_base>=0"),
    ],
)
def test_loader_rejects_unimplemented_band_semantics(
    tmp_path: Path, section: str, key: str, value: object
) -> None:
    data = json.loads((ROOT / "resources" / "deal_policy.v1.json").read_text(encoding="utf-8"))
    data["decision_policy"][section][key] = value
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load_deal_policy(path)


def test_unknown_condition_signal_and_negative_cost_are_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown structured"):
        _evaluate(_candidate(condition_signals=("free text",)))
    with pytest.raises(ValueError, match="non-negative"):
        _evaluate(_candidate(known_extra_costs_minor=-1))
    with pytest.raises(ValueError, match="unique"):
        evaluate_deal_batch((_candidate(), _candidate()), POLICY, _catalog())
