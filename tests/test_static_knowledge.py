import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.hardware import FrozenObject
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog

RESOURCES = Path(__file__).parents[1] / "resources"


def _modified(tmp_path: Path, name: str, change: Callable[[dict[str, Any]], None]) -> Path:
    source = RESOURCES / name
    payload = json.loads(source.read_text(encoding="utf-8"))
    change(payload)
    target = tmp_path / name
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return target


def test_runtime_assets_load_as_immutable_knowledge() -> None:
    catalog = load_hardware_catalog(RESOURCES / "hardware_catalog.v1.json")
    policy = load_deal_policy(RESOURCES / "deal_policy.v1.json")

    assert (len(catalog.cpu_models), len(catalog.gpu_models), len(catalog.laptop_families)) == (
        98,
        74,
        39,
    )
    assert policy.schema_version == catalog.schema_version == "1"
    assert policy.condition_policy.hard_reject
    assert policy.profile.purchase_budget.soft_min_kzt == 40_000
    assert policy.market_learning.disappearance_proxy_enabled is False
    seeds = cast(FrozenObject, policy.sections["historical_calibration_seeds"])
    decision = cast(FrozenObject, policy.sections["decision_policy"])
    assert seeds["use_weight"] == "eligible_user_closed_sold_deal"
    assert "margin_base" in cast(tuple[str, ...], decision["priority_order"])
    with pytest.raises(TypeError):
        cast(FrozenObject, policy.sections["profile"])["auto_expand_geography"] = True  # type: ignore[index]
    with pytest.raises(TypeError):
        catalog.metadata["status"] = "draft"  # type: ignore[index]


@pytest.mark.parametrize(
    "asset,change",
    [
        ("hardware_catalog.v1.json", lambda item: item.update(schema_version="2")),
        ("deal_policy.v1.json", lambda item: item.update(schema_version="2")),
        ("hardware_catalog.v1.json", lambda item: item["cpu_models"][0].update(comparison_tier=99)),
        (
            "hardware_catalog.v1.json",
            lambda item: item["gpu_models"][0].update(tgp_sensitive="false"),
        ),
        ("hardware_catalog.v1.json", lambda item: item["gpu_models"][0]["aliases"].append("520")),
        (
            "hardware_catalog.v1.json",
            lambda item: item["gpu_models"][1]["aliases"].append("HD-520"),
        ),
        (
            "hardware_catalog.v1.json",
            lambda item: item["cpu_models"][1]["aliases"].append("intel n95"),
        ),
        (
            "hardware_catalog.v1.json",
            lambda item: item["laptop_families"][0]["aliases"].append("---"),
        ),
        (
            "deal_policy.v1.json",
            lambda item: item["profile"]["purchase_budget_kzt"].update(soft_max=0),
        ),
        (
            "deal_policy.v1.json",
            lambda item: item["market_learning"]["quick_sale_quantiles"].update(base=0.1),
        ),
        (
            "deal_policy.v1.json",
            lambda item: item["comparator_levels"]["A"]["requirements"].append("unknown_reference"),
        ),
        (
            "deal_policy.v1.json",
            lambda item: item["condition_policy"]["reserve_triggers"][
                "missing_charger_gaming"
            ].update(fallback_kzt=1),
        ),
        (
            "deal_policy.v1.json",
            lambda item: item["historical_calibration_seeds"].update(
                use_weight="user_closed_sold_deal"
            ),
        ),
        (
            "deal_policy.v1.json",
            lambda item: item["historical_calibration_seeds"].update(
                use_weight="active_asking_price"
            ),
        ),
        (
            "deal_policy.v1.json",
            lambda item: item["decision_policy"]["priority_order"].__setitem__(
                3, "net_margin_base"
            ),
        ),
    ],
)
def test_invalid_runtime_asset_is_rejected(
    tmp_path: Path, asset: str, change: Callable[[dict[str, Any]], None]
) -> None:
    path = _modified(tmp_path, asset, change)
    loader = load_hardware_catalog if asset.startswith("hardware") else load_deal_policy
    with pytest.raises(ConfigurationError, match="Invalid (hardware catalog|deal policy)"):
        loader(path)


@pytest.mark.parametrize(
    "key,value",
    [
        ("detail_or_ocr_confirmed_hardware", -1),
        ("summary_exact_model_plus_cpu_gpu", -0.1),
        ("summary_partial_compatible_family_hardware", -0.1),
        ("ambiguous_hardware", -1),
        ("detail_or_ocr_confirmed_hardware", 0),
        ("summary_exact_model_plus_cpu_gpu", 1.0),
        ("summary_partial_compatible_family_hardware", 0.75),
        ("ambiguous_hardware", 1),
    ],
)
def test_deal_policy_rejects_negative_or_unordered_evidence_weights(
    tmp_path: Path, key: str, value: int | float
) -> None:
    def change(payload: dict[str, Any]) -> None:
        payload["market_learning"]["evidence_weights"][key] = value

    path = _modified(tmp_path, "deal_policy.v1.json", change)
    with pytest.raises(ConfigurationError, match="Invalid deal policy"):
        load_deal_policy(path)


def test_hardware_catalog_rejects_duplicate_json_keys(tmp_path: Path) -> None:
    path = tmp_path / "catalog.json"
    path.write_text('{"schema_version":"1","schema_version":"2"}', encoding="utf-8")
    with pytest.raises(ConfigurationError, match="duplicate JSON key"):
        load_hardware_catalog(path)


def test_cpu_architecture_is_exact_model_data() -> None:
    catalog = load_hardware_catalog(RESOURCES / "hardware_catalog.v1.json")
    budget = catalog.cpu_for("AMD Ryzen 5 7520U")
    powerful = catalog.cpu_for("AMD Ryzen 7 7840HS")
    assert budget is not None and powerful is not None
    assert (budget.architecture, budget.market_bucket) == ("Zen 2", "budget")
    assert (powerful.architecture, powerful.market_bucket) == ("Zen 4", "high_performance")
