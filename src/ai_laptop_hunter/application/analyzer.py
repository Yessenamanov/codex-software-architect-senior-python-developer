"""Deterministic, evidence-first extraction of explicitly stated laptop facts."""

from __future__ import annotations

import re
from collections.abc import Iterable

from ai_laptop_hunter.application.hardware_matching import HardwareMatcher
from ai_laptop_hunter.domain.evidence import AnalysisResult, EvidenceSource, ExtractedFact
from ai_laptop_hunter.domain.hardware import CpuModel, GpuModel, HardwareCatalog

_CPU_PATTERNS = (
    re.compile(r"\b(?:intel\s+)?core\s+(?:ultra\s+)?i?[3579][\s-]+\d{3,5}[a-z]{0,3}\b", re.I),
    re.compile(r"\b(?:amd\s+)?ryzen\s+[3579]\s+\d{4,5}[a-z]{0,3}\b", re.I),
    re.compile(r"\bi[3579][-\s]+\d{3,5}[a-z]{0,3}\b", re.I),
)
_GPU_PATTERN = re.compile(
    r"\b(?:(?:nvidia|geforce)\s+)*(?:rtx|gtx)\s*\d{3,4}(?:\s*(?:ti|super))?\b", re.I
)
_RAM_PATTERN = re.compile(r"\b(\d{1,3})\s*(?:gb|гб)\s*(?:ram|озу)\b", re.I)
_SSD_PATTERNS = (
    re.compile(r"\bssd\s*(\d{2,4})\s*(?:gb|гб)\b", re.I),
    re.compile(r"\b(\d{2,4})\s*(?:gb|гб)\s*ssd\b", re.I),
)
_SOURCE_PRECEDENCE = (EvidenceSource.OCR, EvidenceSource.DESCRIPTION, EvidenceSource.TITLE)


class EvidenceFirstAnalyzer:
    """Extract only stated values; unknown and conflicting data remain visible."""

    def __init__(self, hardware_catalog: HardwareCatalog | None = None) -> None:
        self._hardware = HardwareMatcher(hardware_catalog) if hardware_catalog else None
        self._catalog = hardware_catalog

    def analyze(self, title: str, description: str | None, ocr_text: str | None) -> AnalysisResult:
        """Apply source precedence while retaining conflicts for later explanation."""
        texts = {
            EvidenceSource.OCR: ocr_text,
            EvidenceSource.DESCRIPTION: description,
            EvidenceSource.TITLE: title,
        }
        candidates = tuple(
            fact
            for source in _SOURCE_PRECEDENCE
            for fact in self._extract_from_text(source, texts[source])
        )
        facts, conflicts = self._select_facts(candidates)
        cpu = next((fact.value for fact in facts if fact.field == "cpu"), None)
        gpu = next((fact.value for fact in facts if fact.field == "gpu"), None)
        return AnalysisResult(
            facts=tuple(facts),
            conflicting_fields=tuple(conflicts),
            cpu_model=self._catalog.cpu_for(cpu) if self._catalog and cpu else None,
            gpu_model=self._catalog.gpu_for(gpu) if self._catalog and gpu else None,
        )

    def _extract_from_text(
        self, source: EvidenceSource, text: str | None
    ) -> Iterable[ExtractedFact]:
        if not text:
            return ()
        cpu_catalog = self._hardware.cpu(text) if self._hardware else None
        gpu_catalog = self._hardware.gpu(text) if self._hardware else None
        cpu = self._first_match(_CPU_PATTERNS, text)
        gpu = _GPU_PATTERN.search(text)
        ram = _RAM_PATTERN.search(text)
        ssd = self._first_match(_SSD_PATTERNS, text)
        facts: list[ExtractedFact] = []
        if cpu_catalog and isinstance(cpu_catalog.model, CpuModel):
            facts.append(ExtractedFact("cpu", cpu_catalog.model.canonical, source))
        elif cpu:
            facts.append(ExtractedFact("cpu", _normalize_cpu(cpu.group(0)), source))
        if gpu_catalog and isinstance(gpu_catalog.model, GpuModel):
            facts.append(ExtractedFact("gpu", gpu_catalog.model.canonical, source))
        elif gpu:
            facts.append(ExtractedFact("gpu", " ".join(gpu.group(0).split()).upper(), source))
        if ram:
            facts.append(ExtractedFact("ram_gb", ram.group(1), source))
        if ssd:
            facts.append(ExtractedFact("ssd_gb", ssd.group(1), source))
        return tuple(facts)

    @staticmethod
    def _first_match(patterns: tuple[re.Pattern[str], ...], text: str) -> re.Match[str] | None:
        return next((match for pattern in patterns if (match := pattern.search(text))), None)

    def _select_facts(
        self,
        candidates: tuple[ExtractedFact, ...],
    ) -> tuple[list[ExtractedFact], list[str]]:
        selected: list[ExtractedFact] = []
        conflicts: list[str] = []
        for field in ("cpu", "gpu", "ram_gb", "ssd_gb"):
            field_facts = [fact for fact in candidates if fact.field == field]
            if not field_facts:
                continue
            chosen = field_facts[0]
            if field == "gpu" and self._catalog:
                first_model = self._catalog.gpu_for(chosen.value)
                if first_model is not None and first_model.kind == "integrated":
                    chosen = next(
                        (
                            fact
                            for fact in field_facts
                            if (model := self._catalog.gpu_for(fact.value)) is not None
                            and model.kind == "discrete"
                        ),
                        chosen,
                    )
            selected.append(chosen)
            if len({fact.value for fact in field_facts}) > 1:
                conflicts.append(field)
        return selected, conflicts


def _normalize_cpu(value: str) -> str:
    return " ".join(value.split()).upper()
