from pathlib import Path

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
