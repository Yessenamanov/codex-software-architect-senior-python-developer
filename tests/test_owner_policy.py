"""Confirmed owner rules stay deterministic and fail open when identity is unclear."""

from pathlib import Path

from ai_laptop_hunter.domain.market_evidence import MarketHardware
from ai_laptop_hunter.domain.owner_policy import evaluate_owner_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog

ROOT = Path(__file__).parents[1]


def test_explicit_intel_mac_is_rejected_but_apple_silicon_and_unknown_are_not() -> None:
    catalog = load_hardware_catalog(ROOT / "resources/hardware_catalog.v1.json")
    intel_mac = evaluate_owner_policy(
        MarketHardware(
            cpu="Intel Core i5-1135G7",
            brand="Apple",
            family="MacBook Pro",
            device_class="laptop",
            exact_model_key="apple-macbook-pro",
        ),
        catalog,
    )
    apple_silicon = evaluate_owner_policy(
        MarketHardware(
            cpu="Apple M1",
            brand="Apple",
            family="MacBook Air",
            exact_model_key="apple-macbook-air",
        ),
        catalog,
    )
    unknown_architecture = evaluate_owner_policy(
        MarketHardware(brand="Apple", family="MacBook Pro"), catalog
    )
    non_mac_intel = evaluate_owner_policy(
        MarketHardware(cpu="Intel Core i5-1135G7", brand="Dell", family="Latitude"), catalog
    )

    assert (intel_mac.result, intel_mac.rule_id) == ("rejected", "pre_m1_mac")
    assert intel_mac.reason == "Правило владельца: Mac до M1 неинтересен"
    assert apple_silicon.result == "not_rejected"
    assert unknown_architecture.result == "not_rejected"
    assert non_mac_intel.result == "not_rejected"
