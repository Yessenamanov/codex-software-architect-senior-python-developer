"""Explainable score aggregation with no hidden coefficients."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RatingAdjustment:
    """One named policy decision with a human-readable reason."""

    code: str
    points: int
    explanation: str


@dataclass(frozen=True, slots=True)
class RatingResult:
    """A bounded result plus every applied contribution and unknown factor."""

    score: int
    base_score: int
    adjustments: tuple[RatingAdjustment, ...]
    unknown_reasons: tuple[str, ...]


class ExplainableRatingEngine:
    """Aggregate policy-supplied adjustments without embedding scoring policy in code."""

    def calculate(
        self,
        base_score: int,
        adjustments: tuple[RatingAdjustment, ...],
        unknown_reasons: tuple[str, ...] = (),
    ) -> RatingResult:
        """Return a score between 0 and 100 with complete traceability."""
        if not 0 <= base_score <= 100:
            raise ValueError("Base score must be between 0 and 100")
        if any(not adjustment.code or not adjustment.explanation for adjustment in adjustments):
            raise ValueError("Every adjustment needs a code and explanation")
        raw_score = base_score + sum(adjustment.points for adjustment in adjustments)
        return RatingResult(
            score=max(0, min(100, raw_score)),
            base_score=base_score,
            adjustments=adjustments,
            unknown_reasons=unknown_reasons,
        )
