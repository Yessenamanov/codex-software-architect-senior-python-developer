"""Negotiation evidence, deliberately separated from uncalibrated price prediction."""

from dataclasses import dataclass
from enum import StrEnum


class NegotiationSignalType(StrEnum):
    """Observable signals that may later support a calibrated negotiation model."""

    PRICE_REDUCTION = "price_reduction"
    NEGOTIABLE_TEXT = "negotiable_text"
    URGENT_SALE = "urgent_sale"
    DISCLOSED_DEFECT = "disclosed_defect"
    INCOMPLETE_DESCRIPTION = "incomplete_description"
    POOR_PHOTOS = "poor_photos"
    LISTING_AGE = "listing_age"
    REPEATED_UPDATE = "repeated_update"


@dataclass(frozen=True, slots=True)
class NegotiationSignal:
    """One observable fact that supports review, not a promised discount."""

    signal_type: NegotiationSignalType
    explanation: str


@dataclass(frozen=True, slots=True)
class NegotiationAssessment:
    """Signals available today; no numeric discount before calibration."""

    signals: tuple[NegotiationSignal, ...]

    @property
    def estimated_discount_percent(self) -> None:
        """A numeric estimate is intentionally unavailable before model calibration."""
        return None
