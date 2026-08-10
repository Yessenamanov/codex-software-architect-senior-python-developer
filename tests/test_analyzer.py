from ai_laptop_hunter.application.analyzer import EvidenceFirstAnalyzer
from ai_laptop_hunter.domain.evidence import EvidenceSource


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
