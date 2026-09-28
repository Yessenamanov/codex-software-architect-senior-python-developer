from pathlib import Path

from ai_laptop_hunter.application.analyzer import EvidenceFirstAnalyzer
from ai_laptop_hunter.domain.evidence import EvidenceSource
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog


def _catalog_analyzer() -> EvidenceFirstAnalyzer:
    path = Path(__file__).parents[1] / "resources" / "hardware_catalog.v1.json"
    return EvidenceFirstAnalyzer(load_hardware_catalog(path))


def test_analyzer_extracts_only_explicit_characteristics() -> None:
    result = EvidenceFirstAnalyzer().analyze(
        title="Laptop for sale",
        description="Intel Core Ultra 7 155H, 16 GB RAM, SSD 512 GB",
        ocr_text=None,
    )

    assert result.value_for("cpu") == "INTEL CORE ULTRA 7 155H"
    assert result.value_for("ram_gb") == "16"
    assert result.value_for("ssd_gb") == "512"
    assert result.conflicting_fields == ()


def test_analyzer_prefers_ocr_and_reports_conflict() -> None:
    result = EvidenceFirstAnalyzer().analyze(
        title="Laptop",
        description="16 GB RAM",
        ocr_text="32 GB RAM",
    )

    ram_fact = next(fact for fact in result.facts if fact.field == "ram_gb")
    assert ram_fact.value == "32"
    assert ram_fact.source is EvidenceSource.OCR
    assert result.conflicting_fields == ("ram_gb",)


def test_analyzer_does_not_guess_missing_values() -> None:
    result = EvidenceFirstAnalyzer().analyze(
        title="Ноутбук в хорошем состоянии",
        description=None,
        ocr_text=None,
    )

    assert result.facts == ()


def test_known_gpu_and_cpu_are_canonical_with_metadata() -> None:
    analyzer = _catalog_analyzer()
    result = analyzer.analyze("Ryzen 5 7520U, Iris Xe, 8 GB RAM, SSD 256 GB", None, None)
    assert result.value_for("cpu") == "AMD Ryzen 5 7520U"
    assert result.cpu_model is not None
    assert (result.cpu_model.architecture, result.cpu_model.market_bucket) == ("Zen 2", "budget")
    assert result.value_for("gpu") == "Intel Iris Xe Graphics"
    assert result.gpu_model is not None and result.gpu_model.kind == "integrated"
    assert (result.value_for("ram_gb"), result.value_for("ssd_gb")) == ("8", "256")


def test_gpu_specificity_and_price_boundary() -> None:
    analyzer = _catalog_analyzer()
    assert analyzer.analyze("165000 ₸", None, None).value_for("gpu") is None
    assert (
        analyzer.analyze("GTX 1650, 165000 ₸", None, None).value_for("gpu")
        == "NVIDIA GeForce GTX 1650 Laptop"
    )
    assert (
        analyzer.analyze("RTX 3050 Ti", None, None).value_for("gpu")
        == "NVIDIA GeForce RTX 3050 Ti Laptop"
    )
    assert (
        analyzer.analyze("RTX 3060", None, None).value_for("gpu")
        == "NVIDIA GeForce RTX 3060 Laptop"
    )
    assert (
        analyzer.analyze("RTX 4050", None, None).value_for("gpu")
        == "NVIDIA GeForce RTX 4050 Laptop"
    )
    assert analyzer.analyze("RTX 30500", None, None).value_for("gpu") is None
    discrete = analyzer.analyze("RTX 3060", None, None).gpu_model
    assert discrete is not None
    assert (discrete.kind, discrete.comparison_tier, discrete.tgp_sensitive) == (
        "discrete",
        7,
        True,
    )


def test_old_and_new_cpu_are_not_inferred_from_generation() -> None:
    analyzer = _catalog_analyzer()
    old = analyzer.analyze("Core i3-8130U", None, None)
    modern = analyzer.analyze("Ryzen 7 7840HS", None, None)
    assert old.value_for("cpu") == "Intel Core i3-8130U"
    assert modern.value_for("cpu") == "AMD Ryzen 7 7840HS"
    assert modern.cpu_model is not None
    assert (modern.cpu_model.architecture, modern.cpu_model.market_bucket) == (
        "Zen 4",
        "high_performance",
    )


def test_explicit_unknown_cpu_remains_evidence_without_metadata() -> None:
    result = _catalog_analyzer().analyze("Ryzen 9 9999HX", None, None)
    assert result.value_for("cpu") == "RYZEN 9 9999HX"
    assert result.cpu_model is None


def test_gpu_uses_existing_source_precedence_and_conflict_rules() -> None:
    result = _catalog_analyzer().analyze(
        "RTX 3050, Core i3-8130U, 8 GB RAM, SSD 256 GB",
        "RTX 3060, Ryzen 5 7520U, 16 GB RAM, SSD 512 GB",
        "RTX 4050, Ryzen 7 7840HS, 32 GB RAM, SSD 1024 GB",
    )
    assert result.value_for("gpu") == "NVIDIA GeForce RTX 4050 Laptop"
    assert next(fact for fact in result.facts if fact.field == "gpu").source is EvidenceSource.OCR
    assert result.value_for("cpu") == "AMD Ryzen 7 7840HS"
    assert (result.value_for("ram_gb"), result.value_for("ssd_gb")) == ("32", "1024")
    assert set(result.conflicting_fields) == {"cpu", "gpu", "ram_gb", "ssd_gb"}


def test_analyzer_selects_discrete_gpu_within_one_evidence_source() -> None:
    result = _catalog_analyzer().analyze(
        "Laptop", "Intel Iris Xe Graphics, NVIDIA RTX3050Ti", None
    )
    assert result.value_for("gpu") == "NVIDIA GeForce RTX 3050 Ti Laptop"
    assert result.gpu_model is not None and result.gpu_model.kind == "discrete"


def test_discrete_gpu_takes_priority_over_integrated_from_higher_precedence_source() -> None:
    result = _catalog_analyzer().analyze(
        "Laptop", "NVIDIA RTX3050Ti", "Intel Iris Xe Graphics"
    )
    assert result.value_for("gpu") == "NVIDIA GeForce RTX 3050 Ti Laptop"
    gpu_fact = next(fact for fact in result.facts if fact.field == "gpu")
    assert gpu_fact.source is EvidenceSource.DESCRIPTION
    assert result.conflicting_fields == ("gpu",)
