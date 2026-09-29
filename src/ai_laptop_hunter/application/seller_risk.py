"""Map persisted Seller Intelligence classification into deal risk."""

from __future__ import annotations

from dataclasses import dataclass

from ai_laptop_hunter.domain.deal_evaluation import Risk


@dataclass(frozen=True, slots=True)
class SellerRiskProjection:
    risk: Risk
    source: str
    seller_type: str | None
    commercial_score: int | None
    commercial_confidence: float | None


def adapt_seller_risk(
    *,
    eligibility: str,
    seller_type: str | None,
    score: int | None,
    confidence: float | None,
    confidence_threshold: float,
) -> SellerRiskProjection:
    if eligibility == "unknown_seller" or seller_type is None:
        risk: Risk = "unknown"
        source = "no_stable_seller"
    elif confidence is None or confidence < confidence_threshold:
        risk = "unknown"
        source = "classification_low_confidence"
    else:
        risk = {"private": "low", "likely_commercial": "medium", "commercial": "high"}.get(
            seller_type, "unknown"
        )  # type: ignore[assignment]
        source = "seller_intelligence"
    return SellerRiskProjection(risk, source, seller_type, score, confidence)
