"""Deterministic token matching for static CPU, GPU and laptop-family aliases."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from ai_laptop_hunter.domain.hardware import (
    CpuModel,
    GpuModel,
    HardwareCatalog,
    LaptopFamily,
    normalized_alias,
)

_TOKENS = re.compile(r"\w+", re.UNICODE)
_CPU_CONTEXT = {"cpu", "processor", "процессор"}
_GPU_CONTEXT = {"gpu", "graphics", "graphic", "видеокарта"}
_VENDOR_CPU_CONTEXT = {"intel": {"intel", "core"}, "amd": {"amd", "ryzen"}}
_VENDOR_GPU_CONTEXT = {
    "intel": {"intel"},
    "amd": {"amd", "radeon"},
    "nvidia": {"nvidia", "geforce"},
}
_GPU_SUFFIXES = {"ti", "super"}
_CONTEXT_RADIUS = 6
_Model = CpuModel | GpuModel | LaptopFamily


@dataclass(frozen=True, slots=True)
class HardwareMatch:
    model: CpuModel | GpuModel | LaptopFamily
    alias: str
    start: int
    end: int


class HardwareMatcher:
    """Match complete normalized tokens, with context for ambiguous short forms."""

    def __init__(self, catalog: HardwareCatalog) -> None:
        self.catalog = catalog

    def cpu(self, text: str) -> HardwareMatch | None:
        return self._first(text, self.catalog.cpu_models, "cpu")

    def gpu(self, text: str) -> HardwareMatch | None:
        return self._first(text, self.catalog.gpu_models, "gpu")

    def family(self, text: str) -> HardwareMatch | None:
        return self._first(text, self.catalog.laptop_families, "family")

    @staticmethod
    def _first(text: str, models: Iterable[_Model], kind: str) -> HardwareMatch | None:
        words = tuple(
            (match.group().casefold(), match.start(), match.end())
            for match in _TOKENS.finditer(text)
        )
        tokens = tuple(word for word, _, _ in words)
        candidates: list[tuple[int, int, int, HardwareMatch]] = []
        for model in models:
            aliases = (
                model.aliases
                if isinstance(model, LaptopFamily)
                else (*model.aliases, model.canonical)
            )
            for alias in aliases:
                expected = normalized_alias(alias)
                width = len(expected)
                for index in range(len(words) - width + 1):
                    if tokens[index : index + width] != expected:
                        continue
                    if not _has_context(tokens, index, width, alias, model, kind):
                        continue
                    if (
                        kind == "gpu"
                        and index + width < len(tokens)
                        and tokens[index + width] in _GPU_SUFFIXES
                        and expected[-1] not in _GPU_SUFFIXES
                    ):
                        continue
                    start, end = words[index][1], words[index + width - 1][2]
                    candidates.append(
                        (-width, -(end - start), start, HardwareMatch(model, alias, start, end))
                    )
        best = min(candidates, key=lambda item: item[:3]) if candidates else None
        return best[3] if best else None


def _has_context(
    tokens: tuple[str, ...], index: int, width: int, alias: str, model: _Model, kind: str
) -> bool:
    nearby = set(
        tokens[max(0, index - _CONTEXT_RADIUS) : min(len(tokens), index + width + _CONTEXT_RADIUS)]
    )
    surrounding = set(tokens[max(0, index - _CONTEXT_RADIUS) : index]) | set(
        tokens[index + width : min(len(tokens), index + width + _CONTEXT_RADIUS)]
    )
    first = normalized_alias(alias)[0]
    if kind == "cpu":
        if first[0].isdigit() or re.fullmatch(r"n\d+", first):
            assert isinstance(model, CpuModel)
            return bool(nearby & (_CPU_CONTEXT | _VENDOR_CPU_CONTEXT[model.vendor]))
        return True
    if kind == "gpu":
        if first[0].isdigit() or re.fullmatch(r"(?:hd|uhd|xe|mx)\d*", first):
            assert isinstance(model, GpuModel)
            return bool(nearby & (_GPU_CONTEXT | _VENDOR_GPU_CONTEXT[model.vendor]))
        return True
    assert isinstance(model, LaptopFamily)
    if len(alias) <= 4 or re.fullmatch(r"[a-z]+\d+", alias, re.I):
        return model.brand.casefold() in surrounding or any(
            part in surrounding for part in normalized_alias(model.family)
        )
    return True
