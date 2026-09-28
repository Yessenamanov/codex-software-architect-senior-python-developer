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
_COMPACT_GPU = re.compile(r"(rtx|gtx|mx)(\d{3,4})(ti|super)?", re.I)
_COMPACT_GPU_SUFFIX = re.compile(r"(\d{3,4})(ti|super)", re.I)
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

    def cpu_matches(self, text: str) -> tuple[HardwareMatch, ...]:
        return self._matches(text, self.catalog.cpu_models, "cpu")

    def gpu_matches(self, text: str) -> tuple[HardwareMatch, ...]:
        return self._matches(text, self.catalog.gpu_models, "gpu")

    def family_matches(self, text: str) -> tuple[HardwareMatch, ...]:
        return self._matches(text, self.catalog.laptop_families, "family")

    @staticmethod
    def _first(text: str, models: Iterable[_Model], kind: str) -> HardwareMatch | None:
        matches = HardwareMatcher._matches(text, models, kind)
        return matches[0] if matches else None

    @staticmethod
    def _matches(text: str, models: Iterable[_Model], kind: str) -> tuple[HardwareMatch, ...]:
        words = (
            _gpu_words(text)
            if kind == "gpu"
            else tuple(
                (match.group().casefold(), match.start(), match.end())
                for match in _TOKENS.finditer(text)
            )
        )
        tokens = tuple(word for word, _, _ in words)
        candidates: list[tuple[int, int, int, int, HardwareMatch]] = []
        for model in models:
            aliases = (
                model.aliases
                if isinstance(model, LaptopFamily)
                else (*model.aliases, model.canonical)
            )
            for alias in aliases:
                expected = (
                    tuple(word for word, _, _ in _gpu_words(alias))
                    if kind == "gpu"
                    else normalized_alias(alias)
                )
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
                    discrete_priority = (
                        0
                        if (
                            kind == "gpu"
                            and isinstance(model, GpuModel)
                            and model.kind == "discrete"
                        )
                        else 1
                    )
                    candidates.append(
                        (
                            discrete_priority,
                            -width,
                            -(end - start),
                            start,
                            HardwareMatch(model, alias, start, end),
                        )
                    )
        matches: list[HardwareMatch] = []
        identities: set[str | tuple[str, str]] = set()
        for _, _, _, _, match in sorted(candidates, key=lambda item: item[:4]):
            model = match.model
            identity = (
                (model.brand.casefold(), model.family.casefold())
                if isinstance(model, LaptopFamily)
                else model.canonical
            )
            if identity not in identities:
                identities.add(identity)
                matches.append(match)
        return tuple(matches)


def _gpu_words(text: str) -> tuple[tuple[str, int, int], ...]:
    words: list[tuple[str, int, int]] = []
    for match in _TOKENS.finditer(text):
        token = match.group().casefold()
        compact = _COMPACT_GPU.fullmatch(token)
        if compact:
            parts = tuple(part for part in compact.groups() if part)
        elif words and words[-1][0] in {"rtx", "gtx"} and (
            suffix := _COMPACT_GPU_SUFFIX.fullmatch(token)
        ):
            parts = suffix.groups()
        else:
            parts = (token,)
        offset = match.start()
        for part in parts:
            words.append((part, offset, offset + len(part)))
            offset += len(part)
    return tuple(words)


def _has_context(
    tokens: tuple[str, ...], index: int, width: int, alias: str, model: _Model, kind: str
) -> bool:
    surrounding = set(tokens[max(0, index - _CONTEXT_RADIUS) : index]) | set(
        tokens[index + width : min(len(tokens), index + width + _CONTEXT_RADIUS)]
    )
    first = normalized_alias(alias)[0]
    if kind == "cpu":
        if first[0].isdigit() or re.fullmatch(r"n\d+", first):
            assert isinstance(model, CpuModel)
            return _short_alias_context(
                tokens, index, width, model.vendor, _CPU_CONTEXT, _VENDOR_CPU_CONTEXT
            )
        return True
    if kind == "gpu":
        if first[0].isdigit() or re.fullmatch(r"(?:hd|uhd|xe|mx)\d*", first):
            assert isinstance(model, GpuModel)
            return _short_alias_context(
                tokens,
                index,
                width,
                model.vendor,
                _GPU_CONTEXT | ({"mx"} if re.fullmatch(r"mx\d{3}", first) else set()),
                _VENDOR_GPU_CONTEXT,
            )
        return True
    assert isinstance(model, LaptopFamily)
    if len(alias) <= 4 or re.fullmatch(r"[a-z]+\d+", alias, re.I):
        return model.brand.casefold() in surrounding or any(
            part in surrounding for part in normalized_alias(model.family)
        )
    return True


def _short_alias_context(
    tokens: tuple[str, ...],
    index: int,
    width: int,
    expected_vendor: str,
    generic_context: set[str],
    vendor_context: dict[str, set[str]],
) -> bool:
    start = max(0, index - _CONTEXT_RADIUS)
    end = min(len(tokens), index + width + _CONTEXT_RADIUS)
    nearby = tokens[start:end]
    vendors = [
        (min(abs(position - index), abs(position - (index + width - 1))), vendor)
        for position in range(start, end)
        if not index <= position < index + width
        for vendor, markers in vendor_context.items()
        if tokens[position] in markers
    ]
    if vendors:
        nearest_distance = min(distance for distance, _ in vendors)
        if any(
            vendor != expected_vendor
            for distance, vendor in vendors
            if distance == nearest_distance
        ):
            return False
    return bool(set(nearby) & (generic_context | vendor_context[expected_vendor]))
