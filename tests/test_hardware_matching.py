from pathlib import Path

import pytest

from ai_laptop_hunter.application.hardware_matching import HardwareMatcher
from ai_laptop_hunter.domain.hardware import CpuModel, GpuModel, LaptopFamily
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog


def _matcher() -> HardwareMatcher:
    path = Path(__file__).parents[1] / "resources" / "hardware_catalog.v1.json"
    return HardwareMatcher(load_hardware_catalog(path))


def test_short_cpu_gpu_and_family_aliases_require_context() -> None:
    matcher = _matcher()
    assert matcher.cpu("Laptop N95, 95000 ₸") is None
    cpu = matcher.cpu("Intel N95")
    assert cpu is not None and isinstance(cpu.model, CpuModel)
    assert cpu.model.canonical == "Intel Processor N95"
    assert matcher.cpu("Intel Core i5 7520U") is None

    assert matcher.gpu("680M, 150000 ₸") is None
    gpu = matcher.gpu("AMD Radeon 680M")
    assert gpu is not None and isinstance(gpu.model, GpuModel)
    assert gpu.model.canonical == "AMD Radeon 680M"
    assert matcher.gpu("NVIDIA GeForce 680M") is None
    older_integrated = matcher.gpu("Intel Core i5-8250U HD 620")
    assert older_integrated is not None and isinstance(older_integrated.model, GpuModel)
    assert older_integrated.model.canonical == "Intel HD Graphics 620"

    assert matcher.family("T480") is None
    family = matcher.family("Lenovo ThinkPad T480")
    assert family is not None and isinstance(family.model, LaptopFamily)
    assert family.model.family == "ThinkPad T"


def test_matcher_accepts_punctuation_variants_but_not_embedded_models() -> None:
    matcher = _matcher()
    assert matcher.gpu("RTX-3060") is not None
    assert matcher.gpu("fooRTX3060bar") is None
    assert matcher.cpu("Ryzen-7-7840HS") is not None
    assert matcher.cpu("X7840HSY") is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("RTX3050", "NVIDIA GeForce RTX 3050 Laptop"),
        ("RTX3050Ti", "NVIDIA GeForce RTX 3050 Ti Laptop"),
        ("RTX 3050Ti", "NVIDIA GeForce RTX 3050 Ti Laptop"),
        ("GTX1650", "NVIDIA GeForce GTX 1650 Laptop"),
        ("MX250", "NVIDIA GeForce MX250"),
        ("MX 250", "NVIDIA GeForce MX250"),
        ("GeForce MX-350", "NVIDIA GeForce MX350"),
        ("NVIDIA MX450", "NVIDIA GeForce MX450"),
    ],
)
def test_compact_gpu_spellings_match_catalog_models(text: str, expected: str) -> None:
    result = _matcher().gpu(text)
    assert result is not None and isinstance(result.model, GpuModel)
    assert result.model.canonical == expected


@pytest.mark.parametrize(
    "text",
    ["165000 ₸", "3050", "3050Ti", "fooRTX3050bar", "RTX30500", "Intel MX250"],
)
def test_compact_gpu_matching_does_not_accept_bare_numbers_or_conflicting_vendor(
    text: str,
) -> None:
    assert _matcher().gpu(text) is None


def test_short_alias_rejects_nearby_conflicting_vendor_even_with_generic_context() -> None:
    matcher = _matcher()
    assert matcher.cpu("CPU Intel 7520U") is None
    assert matcher.gpu("GPU NVIDIA 680M") is None
    assert matcher.gpu("AMD 680M NVIDIA") is None
    assert matcher.cpu("CPU AMD 7520U") is not None
    assert matcher.gpu("GPU AMD 680M") is not None


@pytest.mark.parametrize(
    "text",
    ["Intel Iris Xe Graphics + NVIDIA RTX3050Ti", "RTX3050Ti + Intel Iris Xe Graphics"],
)
def test_discrete_gpu_wins_when_both_kinds_are_stated(text: str) -> None:
    result = _matcher().gpu(text)
    assert result is not None and isinstance(result.model, GpuModel)
    assert result.model.canonical == "NVIDIA GeForce RTX 3050 Ti Laptop"
    assert result.model.kind == "discrete"
