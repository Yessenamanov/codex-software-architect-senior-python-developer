from ai_laptop_hunter.application.seller_risk import adapt_seller_risk


def test_persisted_seller_classification_mapping() -> None:
    def risk(eligibility: str, seller_type: str | None, confidence: float | None) -> str:
        return adapt_seller_risk(
            eligibility=eligibility,
            seller_type=seller_type,
            score=90,
            confidence=confidence,
            confidence_threshold=0.8,
        ).risk

    assert risk("unknown_seller", None, None) == "unknown"
    assert risk("eligible", "private", 0.9) == "low"
    assert risk("eligible", "likely_commercial", 0.9) == "medium"
    assert risk("eligible", "commercial", 0.9) == "high"
    assert risk("eligible", "commercial", 0.79) == "unknown"
    assert risk("filtered_commercial", "commercial", 0.9) == "high"
