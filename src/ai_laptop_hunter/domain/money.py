"""Money values and strict parsing of verified OLX.kz price text."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ai_laptop_hunter.domain.errors import SourceContractError

_KZT_PRICE_PATTERN = re.compile(
    r"^(?P<amount>[\d\s\u00a0]+)\s*тг\.?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Money:
    """An integer amount in the smallest unit for the supported currency."""

    minor_amount: int
    currency_code: str


def parse_olx_kzt_price(price_text: str | None) -> Money | None:
    """Parse a positive explicit OLX.kz tenge price or return unknown otherwise."""
    if price_text is None or not price_text.strip():
        return None
    match = _KZT_PRICE_PATTERN.fullmatch(price_text.strip())
    if match is None:
        return None
    amount = int(re.sub(r"[\s\u00a0]", "", match.group("amount")))
    if amount < 0:
        raise SourceContractError("OLX price cannot be negative")
    if amount == 0:
        return None
    return Money(minor_amount=amount, currency_code="KZT")
