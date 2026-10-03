"""Project received OLX summary cards into minimal market evidence."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from typing import Literal

from ai_laptop_hunter.application.analyzer import EvidenceFirstAnalyzer
from ai_laptop_hunter.application.hardware_matching import HardwareMatcher
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.hardware import (
    CpuModel,
    GpuModel,
    HardwareCatalog,
    LaptopFamily,
    normalized_alias,
)
from ai_laptop_hunter.domain.knowledge import KnowledgeBase, LaptopKnowledge
from ai_laptop_hunter.domain.listings import ListingSummary
from ai_laptop_hunter.domain.market_evidence import (
    MarketHardware,
    SourceScope,
    SummaryMarketObservation,
)
from ai_laptop_hunter.domain.money import parse_olx_kzt_price
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)

SUMMARY_PARSER_VERSION = "summary-title-v1"


class ObserveMarketSummary:
    """Only explicit title facts may enter the summary-price projection."""

    def __init__(
        self,
        repository: SQLiteMarketSummaryRepository,
        catalog: HardwareCatalog,
        knowledge_base: KnowledgeBase,
    ) -> None:
        self._repository = repository
        self._catalog = catalog
        self._knowledge = knowledge_base
        self._analyzer = EvidenceFirstAnalyzer(catalog)
        self._matcher = HardwareMatcher(catalog)

    def execute(
        self,
        summary: ListingSummary,
        *,
        observed_at: datetime,
        run_id: str,
        source_parser_version: str,
        search_minimum_price_minor: int | None,
        search_maximum_price_minor: int | None,
        search_bounds_known: bool,
        source_scope: SourceScope = "legacy_unverified",
    ) -> None:
        price = parse_olx_kzt_price(summary.price_text)
        hardware, evidence_quality = self._hardware(summary.title)
        self._repository.upsert(
            SummaryMarketObservation(
                listing_id=summary.source_id,
                city_key=normalize_city(summary.location_date_text),
                asking_price_minor=None if price is None else price.minor_amount,
                currency_code=None if price is None else price.currency_code,
                observed_at=observed_at,
                title_sha256=sha256(summary.title.encode("utf-8")).hexdigest(),
                hardware=hardware,
                evidence_quality=evidence_quality,
                parser_version=f"{SUMMARY_PARSER_VERSION}|{source_parser_version}",
                catalog_version=self._catalog.schema_version,
                knowledge_version=self._knowledge.schema_version,
                run_id=run_id,
                search_minimum_price_minor=search_minimum_price_minor,
                search_maximum_price_minor=search_maximum_price_minor,
                search_bounds_known=search_bounds_known,
                bounded_newest_first=True,
                source_scope=source_scope,
            )
        )

    def invalidate_private_scope(self, listing_id: str) -> None:
        self._repository.invalidate_private_scope(listing_id)

    def reconcile_accepted_detail(
        self, listing_id: str, run_id: str, price_text: str | None,
    ) -> None:
        price = parse_olx_kzt_price(price_text)
        if not self._repository.reconcile_accepted_detail_price(
            listing_id, run_id,
            None if price is None else price.minor_amount,
            None if price is None else price.currency_code,
        ):
            raise SourceContractError("Accepted detail has no current verified private summary")

    def _hardware(
        self, title: str
    ) -> tuple[MarketHardware, Literal["exact_summary", "partial_summary", "ambiguous"]]:
        analyzed = self._analyzer.analyze(title, None, None)
        cpus = tuple(
            match.model
            for match in self._matcher.cpu_matches(title)
            if isinstance(match.model, CpuModel)
        )
        gpus = tuple(
            match.model
            for match in self._matcher.gpu_matches(title)
            if isinstance(match.model, GpuModel)
        )
        discrete = tuple(gpu for gpu in gpus if gpu.kind == "discrete")
        selected_gpus = discrete if discrete else gpus
        families = tuple(
            match.model
            for match in self._matcher.family_matches(title)
            if isinstance(match.model, LaptopFamily)
        )
        ambiguous = len(cpus) > 1 or len(selected_gpus) > 1 or len(families) > 1
        cpu = cpus[0] if len(cpus) == 1 and analyzed.cpu_model == cpus[0] else None
        gpu = selected_gpus[0] if len(selected_gpus) == 1 else None
        family = families[0] if len(families) == 1 else None
        knowledge = self._exact_knowledge(title)
        if knowledge is not None and family is None and not families:
            compatible = tuple(
                item
                for item in self._catalog.laptop_families
                if item.brand.casefold() == knowledge.manufacturer.casefold()
                and item.family.casefold() == knowledge.product_line.casefold()
            )
            family = compatible[0] if len(compatible) == 1 else None
        if (
            knowledge is not None
            and family is not None
            and (
                knowledge.manufacturer.casefold() != family.brand.casefold()
                or knowledge.product_line.casefold() != family.family.casefold()
            )
        ):
            knowledge = None
        if ambiguous:
            cpu = None if len(cpus) > 1 else cpu
            gpu = None if len(selected_gpus) > 1 else gpu
            family = None if len(families) > 1 else family
            knowledge = None
        hardware = MarketHardware(
            cpu=None if cpu is None else cpu.canonical,
            gpu=None if gpu is None else gpu.canonical,
            gpu_kind=None if gpu is None else gpu.kind,
            ram_gb=_positive_int(analyzed.value_for("ram_gb")),
            ssd_gb=_positive_int(analyzed.value_for("ssd_gb")),
            brand=None if family is None else family.brand,
            family=None if family is None else family.family,
            device_class=None if family is None else family.device_class,
            exact_model_key=None if knowledge is None else _model_key(knowledge),
        )
        if ambiguous:
            quality: Literal["exact_summary", "partial_summary", "ambiguous"] = "ambiguous"
        elif knowledge is not None and cpu is not None and gpu is not None:
            quality = "exact_summary"
        elif family is not None and cpu is not None and gpu is not None:
            quality = "partial_summary"
        else:
            quality = "ambiguous"
        return hardware, quality

    def _exact_knowledge(self, title: str) -> LaptopKnowledge | None:
        record = self._knowledge.find_in_text(title)
        if record is None:
            return None
        title_tokens = normalized_alias(title)
        for alias in record.aliases:
            alias_tokens = normalized_alias(alias)
            if any(
                title_tokens[index : index + len(alias_tokens)] == alias_tokens
                for index in range(len(title_tokens) - len(alias_tokens) + 1)
            ):
                return record
        return None


def _positive_int(value: str | None) -> int | None:
    if value is None:
        return None
    number = int(value)
    return number if number > 0 else None


def _model_key(knowledge: LaptopKnowledge) -> str:
    return "|".join(
        " ".join(normalized_alias(value))
        for value in (knowledge.manufacturer, knowledge.product_line, knowledge.model)
    )
