"""Deterministic, evidence-first extraction of explicitly stated laptop facts."""

from __future__ import annotations

import re
from collections.abc import Iterable

from ai_laptop_hunter.domain.evidence import AnalysisResult, EvidenceSource, ExtractedFact

_CPU_PATTERNS = (
    re.compile(r"\b(?:intel\s+)?core\s+(?:ultra\s+)?[3579]\s+\d{3,5}[a-z]{0,3}\b", re.I),
    re.compile(r"\bryzen\s+[3579]\s+\d{4,5}[a-z]{0,3}\b", re.I),
)
_RAM_PATTERN = re.compile(r"\b(\d{1,3})\s*(?:gb|гб)\s*(?:ram|озу)\b", re.I)
_SSD_PATTERNS = (
    re.compile(r"\bssd\s*(\d{2,4})\s*(?:gb|гб)\b", re.I),
    re.compile(r"\b(\d{2,4})\s*(?:gb|гб)\s*ssd\b", re.I),
)
_SOURCE_PRECEDENCE = (EvidenceSource.OCR, EvidenceSource.DESCRIPTION, EvidenceSource.TITLE)


class EvidenceFirstAnalyzer:
    """Extract only stated values; unknown and conflicting data remain visible."""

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
        return AnalysisResult(facts=tuple(facts), conflicting_fields=tuple(conflicts))

    def _extract_from_text(
        self, source: EvidenceSource, text: str | None
    ) -> Iterable[ExtractedFact]:
        if not text:
            return ()
        cpu = self._first_match(_CPU_PATTERNS, text)
        ram = _RAM_PATTERN.search(text)
        ssd = self._first_match(_SSD_PATTERNS, text)
        facts: list[ExtractedFact] = []
        if cpu:
            facts.append(ExtractedFact("cpu", _normalize_cpu(cpu.group(0)), source))
        if ram:
            facts.append(ExtractedFact("ram_gb", ram.group(1), source))
        if ssd:
            facts.append(ExtractedFact("ssd_gb", ssd.group(1), source))
        return tuple(facts)

    @staticmethod
    def _first_match(patterns: tuple[re.Pattern[str], ...], text: str) -> re.Match[str] | None:
        return next((match for pattern in patterns if (match := pattern.search(text))), None)

    @staticmethod
    def _select_facts(
        candidates: tuple[ExtractedFact, ...],
    ) -> tuple[list[ExtractedFact], list[str]]:
        selected: list[ExtractedFact] = []
        conflicts: list[str] = []
        for field in ("cpu", "ram_gb", "ssd_gb"):
            field_facts = [fact for fact in candidates if fact.field == field]
            if not field_facts:
                continue
            selected.append(field_facts[0])
            if len({fact.value for fact in field_facts}) > 1:
                conflicts.append(field)
        return selected, conflicts


def _normalize_cpu(value: str) -> str:
    return " ".join(value.split()).upper()
