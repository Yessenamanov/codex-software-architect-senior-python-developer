from ai_laptop_hunter.application.analyzer import EvidenceFirstAnalyzer
from ai_laptop_hunter.application.listing_analysis import ListingAnalysisService
from ai_laptop_hunter.domain.knowledge import KnowledgeBase, LaptopKnowledge
from ai_laptop_hunter.domain.listings import ListingDetails
from ai_laptop_hunter.domain.ocr import OcrDocument, OcrLine


def test_listing_analysis_combines_ocr_and_curated_knowledge() -> None:
    knowledge_base = KnowledgeBase(
        schema_version="1",
        records=(
            LaptopKnowledge(
                manufacturer="Example",
                product_line="Business",
                model="One",
                aliases=("Example One",),
                source_urls=("https://manufacturer.example/specifications/one",),
                liquidity_label="high",
            ),
        ),
    )
    service = ListingAnalysisService(EvidenceFirstAnalyzer(), knowledge_base)
    listing = ListingDetails(
        source_id="listing",
        source_url="https://example.invalid/listing",
        title="Example One laptop",
        price_text=None,
        description=None,
        published_at_text=None,
        photo_urls=(),
    )
    ocr = OcrDocument(lines=(OcrLine("16 GB RAM", 0.98),))

    result = service.analyze(listing, ocr)

    assert result.extracted.value_for("ram_gb") == "16"
    assert result.knowledge is not None
    assert result.knowledge.model == "One"
