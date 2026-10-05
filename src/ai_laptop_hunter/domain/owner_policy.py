"""Explicit deterministic owner preferences, separate from learned personalization."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ai_laptop_hunter.domain.hardware import HardwareCatalog
from ai_laptop_hunter.domain.market_evidence import MarketHardware

OWNER_POLICY_VERSION = "1"
PRE_M1_MAC_REASON = "Правило владельца: Mac до M1 неинтересен"
OWNER_POLICY_HARD_REJECT_CODE = "owner_pre_m1_mac"


@dataclass(frozen=True, slots=True)
class OwnerPolicyResult:
    version: str
    result: str
    rule_id: str | None
    reason: str | None


def evaluate_owner_policy(
    hardware: MarketHardware, catalog: HardwareCatalog
) -> OwnerPolicyResult:
    """Reject only an explicitly identified Apple Mac with catalog-confirmed Intel CPU."""
    brand_is_apple = (hardware.brand or "").strip().casefold() == "apple"
    mac_identity = " ".join(
        value or ""
        for value in (hardware.family, hardware.device_class, hardware.exact_model_key)
    ).casefold()
    is_explicit_mac = bool(re.search(r"(?:^|[^a-z0-9])mac(?:book)?(?:$|[^a-z0-9])", mac_identity))
    cpu = catalog.cpu_for(hardware.cpu) if hardware.cpu is not None else None
    if brand_is_apple and is_explicit_mac and cpu is not None and cpu.vendor.casefold() == "intel":
        return OwnerPolicyResult(OWNER_POLICY_VERSION, "rejected", "pre_m1_mac", PRE_M1_MAC_REASON)
    return OwnerPolicyResult(OWNER_POLICY_VERSION, "not_rejected", None, None)
