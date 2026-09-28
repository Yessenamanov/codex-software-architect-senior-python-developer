"""Exact structural schema for the approved deal policy v1 JSON.

The schema is explicit so malformed or unknown fields cannot silently become policy.
"""

from __future__ import annotations

from typing import Any

POLICY_SHAPE: dict[str, Any] = {
    "schema_version": "text",
    "status": "text",
    "profile": {
        "purchase_budget_kzt": {
            "soft_min": "integer",
            "soft_max": "integer",
            "hard_filter": "boolean",
            "note": "text",
        },
        "default_cities": ["text"],
        "optional_city_groups": [["text"]],
        "auto_expand_geography": "boolean",
        "preferred_brands_soft": ["text"],
        "explicit_no_name_reject": ["text"],
        "target_resale_days": {"excellent_max": "integer", "acceptable_max": "integer"},
        "costs_kzt": {
            "baseline_refurbishment": "integer",
            "conditional_minor_repair_unit": "integer",
            "conditional_minor_repair_cap": "integer",
            "missing_charger_non_gaming_fallback": "integer",
            "missing_charger_gaming_fallback": "integer",
        },
    },
    "invariants": {
        "no_invented_hardware": "boolean",
        "no_invented_sale_price": "boolean",
        "unknown_is_not_bad": "boolean",
        "self_predictions_may_train_model": "boolean",
        "human_decision_remains_final": "boolean",
        "seller_eligibility_gate_precedes_scoring": "boolean",
        "no_disappearance_sale_inference": "boolean",
        "same_city_market_only": "boolean",
        "context_safe_hardware_and_defect_parsing": "boolean",
    },
    "collector_selection": {
        "detail_target_default": "integer",
        "exploitation_fraction": "number",
        "exploration_fraction": "number",
        "minimum_exploration_slots": "integer",
        "open_first_n_without_ranking": "boolean",
        "summary_scan_scope": "text",
        "selection_rule": "text",
        "provisional_search_pages_per_run": "integer",
        "multi_city_strategy_until_explicit_approval": "text",
    },
    "market_learning": {
        "automatic": "boolean",
        "use_human_labels_for_market_price": "boolean",
        "confirmed_sale_inference_from_disappearance": "boolean",
        "recency_half_life_days": "integer",
        "maximum_observation_age_days": "integer",
        "outlier_filter": {"method": "text", "multiplier": "number"},
        "source_weights": {
            "eligible_user_closed_sold_deal": "integer",
            "active_asking_price": "integer",
        },
        "similarity_weights": {"A": "integer", "B": "number", "C": "number", "D": "number"},
        "effective_sample_size": {
            "high_confidence_min": "integer",
            "medium_confidence_min": "integer",
        },
        "high_confidence_max_spread_ratio": "number",
        "quick_sale_quantiles": {"low": "number", "base": "number", "high": "number"},
        "confidence_quantiles": {"median": "number", "upper": "number"},
        "insufficient_evidence": "text",
        "disappearance_proxy": {
            "enabled": "boolean",
            "reason": "text",
            "future_requirement": "text",
        },
        "same_city_only": "boolean",
        "cross_city_pooling": "boolean",
        "evidence_weights": {
            "detail_or_ocr_confirmed_hardware": "integer",
            "summary_exact_model_plus_cpu_gpu": "number",
            "summary_partial_compatible_family_hardware": "number",
            "ambiguous_hardware": "integer",
        },
        "closed_sold_eligibility_requirements": ["text"],
        "recency_timestamp_rule": "text",
    },
    "comparator_levels": {
        "A": {"description": "text", "requirements": ["text"]},
        "B": {"description": "text", "requirements": ["text"]},
        "C": {"description": "text", "requirements": ["text"]},
        "D": {"description": "text", "requirements": ["text"]},
    },
    "condition_policy": {
        "hard_reject": ["text"],
        "reserve_triggers": {
            "missing_keyboard_key": {"units": "integer", "risk": "text"},
            "structural_hinge_or_case_damage": {"units": "integer", "risk": "text"},
            "weak_battery_non_gaming": {"units": "integer", "risk": "text"},
            "missing_charger_non_gaming": {
                "known_cost_override": "boolean",
                "fallback_kzt": "integer",
                "risk": "text",
            },
            "missing_charger_gaming": {
                "known_cost_override": "boolean",
                "fallback_kzt": "integer",
                "risk": "text",
            },
            "generic_minor_repair_uncertainty": {"units": "integer", "risk": "text"},
        },
        "accepted_without_extra_reserve": ["text"],
    },
    "deal_economics": {
        "formula": "text",
        "store_range": ["text"],
        "baseline_refurbishment_always_applied": "boolean",
    },
    "liquidity": {
        "bands": ["text"],
        "fast": "text",
        "normal": "text",
        "slow": "text",
        "user_closed_deals_have_priority": "boolean",
        "disappearance_is_not_sale": "boolean",
    },
    "decision_policy": {
        "priority_order": ["text"],
        "margin_guidance_kzt": {
            "hot_typical": "integer",
            "clearly_attractive": "integer",
            "lower_valid_profit": "integer",
        },
        "scarcity_rule": {
            "stronger_candidate_definition": "text",
            "stronger_candidate_count_threshold": "integer",
            "lower_margin_potential_range_kzt": {"min": "integer", "max_exclusive": "integer"},
        },
        "bands": {
            "hot": {"all": ["text"], "liquidity_condition": "text"},
            "potential": {"any": ["text"], "requires": "text"},
            "ordinary": {"any": ["text"]},
            "bad": {"any": ["text"]},
        },
    },
    "confidence": {
        "market": {"high": "text", "medium": "text", "low": "text"},
        "evidence": {"high": "text", "medium": "text", "low": "text"},
        "final": "text",
    },
    "human_feedback": {
        "labels": ["text"],
        "purpose": "text",
        "self_predictions_may_train_model": "boolean",
        "activation_requires_holdout_validation": "boolean",
        "minimum_initial_calibration_labels": "integer",
        "preferred_reliable_evaluation_target": "integer",
    },
    "historical_calibration_seeds": {"note": "text", "use_weight": "text"},
    "bootstrap_heuristics": {"status": "text", "items": ["text"]},
}
