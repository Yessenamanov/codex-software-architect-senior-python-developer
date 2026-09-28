"""Validate and load the immutable hardware catalog from JSON."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.hardware import (
    CpuModel,
    GpuModel,
    HardwareCatalog,
    LaptopFamily,
    normalized_alias,
)
from ai_laptop_hunter.infrastructure.static_knowledge.validation import (
    boolean_at,
    frozen_object,
    integer_at,
    list_at,
    object_at,
    read_document,
    text_at,
    texts_at,
)

_ROOT_KEYS = {
    "schema_version",
    "status",
    "purpose",
    "coverage",
    "comparison_tier_scale",
    "normalization",
    "cpu_models",
    "gpu_models",
    "memory",
    "storage",
    "laptop_families",
    "brand_policy",
    "condition_tokens",
    "source_references",
    "notes",
    "matching_policy",
    "condition_matching_policy",
}


def load_hardware_catalog(path: Path) -> HardwareCatalog:
    """Reject the whole document on any invalid record or conflicting alias."""
    try:
        data = object_at(read_document(path, "hardware catalog"), "catalog", _ROOT_KEYS)
        if data["schema_version"] != "1" or data["status"] != "runtime":
            raise ValueError("unsupported hardware catalog schema or status")
        text_at(data["purpose"], "purpose")
        tiers = object_at(data["comparison_tier_scale"], "comparison_tier_scale", {"cpu", "gpu"})
        bounds = {}
        for kind in ("cpu", "gpu"):
            entry = object_at(tiers[kind], f"comparison_tier_scale.{kind}", {"min", "max", "rule"})
            low = integer_at(entry["min"], f"{kind}.min", 1)
            high = integer_at(entry["max"], f"{kind}.max", low)
            text_at(entry["rule"], f"{kind}.rule")
            bounds[kind] = (low, high)
        cpus = tuple(
            _cpu(item, index, bounds["cpu"])
            for index, item in enumerate(list_at(data["cpu_models"], "cpu_models"))
        )
        gpus = tuple(
            _gpu(item, index, bounds["gpu"])
            for index, item in enumerate(list_at(data["gpu_models"], "gpu_models"))
        )
        families = tuple(
            _family(item, index)
            for index, item in enumerate(list_at(data["laptop_families"], "laptop_families"))
        )
        _unique_models(cpus, "cpu")
        _unique_models(gpus, "gpu")
        _unique_families(families)
        _metadata(data, len(cpus), len(gpus), len(families))
        return HardwareCatalog(
            schema_version="1",
            cpu_models=cpus,
            gpu_models=gpus,
            laptop_families=families,
            ram_buckets_gb=tuple(data["memory"]["capacity_buckets_gb"]),
            ssd_buckets_gb=tuple(data["storage"]["ssd_capacity_buckets_gb"]),
            metadata=frozen_object(
                {
                    key: value
                    for key, value in data.items()
                    if key not in {"cpu_models", "gpu_models", "laptop_families"}
                }
            ),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(f"Invalid hardware catalog: {path}: {error}") from error


def _cpu(value: Any, index: int, bounds: tuple[int, int]) -> CpuModel:
    location = f"cpu_models[{index}]"
    item = object_at(
        value,
        location,
        {
            "canonical",
            "vendor",
            "architecture",
            "segment",
            "market_bucket",
            "comparison_tier",
            "aliases",
        },
    )
    vendor = text_at(item["vendor"], f"{location}.vendor")
    if vendor not in {"intel", "amd"}:
        raise ValueError(f"{location}.vendor is unknown")
    segment = text_at(item["segment"], f"{location}.segment")
    if segment not in {"entry", "U", "P", "H", "HS", "HX"}:
        raise ValueError(f"{location}.segment is unknown")
    bucket = text_at(item["market_bucket"], f"{location}.market_bucket")
    if bucket not in {
        "entry",
        "budget",
        "legacy",
        "mainstream_old",
        "mainstream",
        "upper_mainstream",
        "performance_value",
        "performance",
        "high_performance",
    }:
        raise ValueError(f"{location}.market_bucket is unknown")
    canonical = text_at(item["canonical"], f"{location}.canonical")
    if not canonical.casefold().startswith("intel " if vendor == "intel" else "amd "):
        raise ValueError(f"{location}.canonical disagrees with vendor")
    return CpuModel(
        canonical,
        vendor,
        text_at(item["architecture"], f"{location}.architecture"),
        segment,
        bucket,
        integer_at(item["comparison_tier"], f"{location}.comparison_tier", *bounds),
        texts_at(item["aliases"], f"{location}.aliases"),
    )


def _gpu(value: Any, index: int, bounds: tuple[int, int]) -> GpuModel:
    location = f"gpu_models[{index}]"
    item = object_at(
        value,
        location,
        {"canonical", "vendor", "kind", "comparison_tier", "aliases", "tgp_sensitive"},
    )
    vendor = text_at(item["vendor"], f"{location}.vendor")
    kind = text_at(item["kind"], f"{location}.kind")
    if vendor not in {"intel", "amd", "nvidia"} or kind not in {"integrated", "discrete"}:
        raise ValueError(f"{location} has unknown vendor or kind")
    aliases = texts_at(item["aliases"], f"{location}.aliases")
    if any(all(token.isdecimal() for token in normalized_alias(alias)) for alias in aliases):
        raise ValueError(f"{location}.aliases contains a bare numeric GPU alias")
    canonical = text_at(item["canonical"], f"{location}.canonical")
    if not canonical.casefold().startswith(
        "nvidia " if vendor == "nvidia" else "amd " if vendor == "amd" else "intel "
    ):
        raise ValueError(f"{location}.canonical disagrees with vendor")
    tgp_sensitive = boolean_at(item["tgp_sensitive"], f"{location}.tgp_sensitive")
    if tgp_sensitive and kind != "discrete":
        raise ValueError(f"{location}.tgp_sensitive requires discrete GPU")
    return GpuModel(
        canonical,
        vendor,
        kind,
        integer_at(item["comparison_tier"], f"{location}.comparison_tier", *bounds),
        aliases,
        tgp_sensitive,
    )


def _family(value: Any, index: int) -> LaptopFamily:
    location = f"laptop_families[{index}]"
    item = object_at(
        value,
        location,
        {"brand", "family", "device_class", "liquidity_prior", "trust_prior", "aliases", "note"},
    )
    device_class = text_at(item["device_class"], f"{location}.device_class")
    if device_class not in {
        "business",
        "business_ultraportable",
        "business_value",
        "gaming",
        "mainstream",
        "mainstream_value",
        "premium_consumer",
        "workstation",
    }:
        raise ValueError(f"{location}.device_class is unknown")
    liquidity = text_at(item["liquidity_prior"], f"{location}.liquidity_prior")
    trust = text_at(item["trust_prior"], f"{location}.trust_prior")
    if liquidity not in {"fast", "normal", "unknown"} or trust not in {"high", "medium"}:
        raise ValueError(f"{location} has invalid priors")
    return LaptopFamily(
        text_at(item["brand"], f"{location}.brand"),
        text_at(item["family"], f"{location}.family"),
        device_class,
        liquidity,
        trust,
        texts_at(item["aliases"], f"{location}.aliases"),
        text_at(item["note"], f"{location}.note"),
    )


def _unique_models(models: tuple[CpuModel, ...] | tuple[GpuModel, ...], label: str) -> None:
    seen: dict[tuple[str, ...], str] = {}
    names: set[str] = set()
    for model in models:
        if model.canonical.casefold() in names:
            raise ValueError(f"duplicate {label} canonical: {model.canonical}")
        names.add(model.canonical.casefold())
        for alias in (*model.aliases, model.canonical):
            key = normalized_alias(alias)
            if not key:
                raise ValueError(f"empty {label} alias")
            if key in seen and seen[key] != model.canonical:
                raise ValueError(f"duplicate/ambiguous normalized {label} alias: {alias}")
            seen[key] = model.canonical


def _unique_families(families: tuple[LaptopFamily, ...]) -> None:
    seen: dict[tuple[str, ...], tuple[str, str]] = {}
    identities: set[tuple[str, str]] = set()
    for family in families:
        identity = (family.brand.casefold(), family.family.casefold())
        if identity in identities:
            raise ValueError(f"duplicate laptop family: {family.brand} {family.family}")
        identities.add(identity)
        for alias in family.aliases:
            key = normalized_alias(alias)
            if not key:
                raise ValueError("empty normalized family alias")
            if key in seen and seen[key] != identity:
                raise ValueError(f"duplicate/ambiguous normalized family alias: {alias}")
            seen[key] = identity


def _metadata(data: dict[str, Any], cpu_count: int, gpu_count: int, family_count: int) -> None:
    coverage = object_at(
        data["coverage"], "coverage", {"cpu_models", "gpu_models", "laptop_families"}
    )
    for key, count in (
        ("cpu_models", cpu_count),
        ("gpu_models", gpu_count),
        ("laptop_families", family_count),
    ):
        if integer_at(coverage[key], f"coverage.{key}") != count:
            raise ValueError(f"coverage.{key} does not match records")
    normalization = object_at(
        data["normalization"],
        "normalization",
        {"casefold", "collapse_whitespace", "preserve_suffixes", "amd_7000_rule", "gpu_rule"},
    )
    for key in ("casefold", "collapse_whitespace"):
        if boolean_at(normalization[key], f"normalization.{key}") is not True:
            raise ValueError(f"normalization.{key} must be true")
    texts_at(normalization["preserve_suffixes"], "normalization.preserve_suffixes")
    for key in ("amd_7000_rule", "gpu_rule"):
        text_at(normalization[key], f"normalization.{key}")
    for section, bucket_key, extra in (
        ("memory", "capacity_buckets_gb", {"low_capacity_soldered", "unknown_upgradeability"}),
        ("storage", "ssd_capacity_buckets_gb", set()),
    ):
        item = object_at(data[section], section, {bucket_key, "priors", *extra})
        buckets = [
            integer_at(value, f"{section}.{bucket_key}", 1)
            for value in list_at(item[bucket_key], f"{section}.{bucket_key}")
        ]
        if buckets != sorted(set(buckets)):
            raise ValueError(f"{section}.{bucket_key} must increase without duplicates")
        priors = object_at(item["priors"], f"{section}.priors")
        if not priors:
            raise ValueError(f"{section}.priors is empty")
        for key, value in priors.items():
            text_at(key, f"{section}.priors key")
            text_at(value, f"{section}.priors.{key}")
        for key in extra:
            text_at(item[key], f"{section}.{key}")
    brands = object_at(
        data["brand_policy"],
        "brand_policy",
        {"preferred_soft", "recognized_secondary", "explicit_reject", "unknown_brand"},
    )
    brand_names = [
        name.casefold()
        for key in ("preferred_soft", "recognized_secondary", "explicit_reject")
        for name in texts_at(brands[key], f"brand_policy.{key}")
    ]
    if len(brand_names) != len(set(brand_names)):
        raise ValueError("brand_policy contains duplicate brands")
    text_at(brands["unknown_brand"], "brand_policy.unknown_brand")
    conditions = object_at(
        data["condition_tokens"],
        "condition_tokens",
        {"hard_reject", "major_negative", "minor_acceptable"},
    )
    for key in conditions:
        texts_at(conditions[key], f"condition_tokens.{key}")
    for index, value in enumerate(list_at(data["source_references"], "source_references")):
        item = object_at(value, f"source_references[{index}]", {"name", "url"})
        text_at(item["name"], f"source_references[{index}].name")
        url = urlsplit(text_at(item["url"], f"source_references[{index}].url"))
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError(f"source_references[{index}].url must be HTTPS")
    texts_at(data["notes"], "notes")
    matching = object_at(
        data["matching_policy"],
        "matching_policy",
        {
            "raw_substring_matching",
            "token_or_boundary_matching",
            "longest_specific_alias_wins",
            "bare_numeric_gpu_aliases_forbidden",
            "ambiguous_short_cpu_alias_requires_cpu_context",
            "ambiguous_family_alias_requires_brand_or_family_context",
            "duplicate_normalized_aliases_must_be_rejected_unless_explicitly_disambiguated",
        },
    )
    for key, expected in (
        ("raw_substring_matching", False),
        *((name, True) for name in matching if name != "raw_substring_matching"),
    ):
        if boolean_at(matching[key], f"matching_policy.{key}") is not expected:
            raise ValueError(f"matching_policy.{key} conflicts with the runtime matcher")
    condition_policy = object_at(
        data["condition_matching_policy"],
        "condition_matching_policy",
        {
            "signals_are_not_automatic_verdicts",
            "hard_reject_requires_positive_assertion",
            "local_negation_context_required",
            "examples_not_to_reject",
            "note",
        },
    )
    for key in (
        "signals_are_not_automatic_verdicts",
        "hard_reject_requires_positive_assertion",
        "local_negation_context_required",
    ):
        if boolean_at(condition_policy[key], f"condition_matching_policy.{key}") is not True:
            raise ValueError(f"condition_matching_policy.{key} must be true")
    texts_at(
        condition_policy["examples_not_to_reject"],
        "condition_matching_policy.examples_not_to_reject",
    )
    text_at(condition_policy["note"], "condition_matching_policy.note")
