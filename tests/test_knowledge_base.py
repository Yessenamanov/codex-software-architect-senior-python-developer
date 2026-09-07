import json
from pathlib import Path

import pytest

from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.infrastructure.knowledge_base.json_file import load_knowledge_base


def test_packaged_knowledge_base_contains_cited_seed_models() -> None:
    knowledge_path = Path(__file__).parents[1] / "resources" / "knowledge_base.json"

    knowledge_base = load_knowledge_base(knowledge_path)

    assert knowledge_base.schema_version == "2"
    assert {record.model for record in knowledge_base.records} == {
        "S340-14IIL",
        "SF314-54",
        "7420",
    }
    assert all(record.source_urls for record in knowledge_base.records)
    assert all(record.liquidity_label is None for record in knowledge_base.records)


def test_knowledge_base_returns_only_unambiguous_curated_match(tmp_path: Path) -> None:
    knowledge_path = tmp_path / "knowledge.json"
    _write_knowledge_base(
        knowledge_path,
        [
            {
                "manufacturer": "Example",
                "product_line": "Business",
                "model": "One",
                "aliases": ["Example One"],
                "source_urls": ["https://manufacturer.example/specifications/one"],
                "liquidity_label": "high",
            }
        ],
    )

    knowledge_base = load_knowledge_base(knowledge_path)

    match = knowledge_base.find_in_text("Selling an Example One laptop")
    assert match is not None
    assert match.model == "One"
    assert match.source_urls == ("https://manufacturer.example/specifications/one",)
    assert knowledge_base.find_in_text("Unknown device") is None


def test_knowledge_base_rejects_duplicate_aliases(tmp_path: Path) -> None:
    knowledge_path = tmp_path / "knowledge.json"
    records: list[dict[str, object]] = [
        {
            "manufacturer": "Example",
            "product_line": "Business",
            "model": "One",
            "aliases": ["Same Alias"],
            "source_urls": ["https://manufacturer.example/specifications/one"],
            "liquidity_label": None,
        },
        {
            "manufacturer": "Other",
            "product_line": "Business",
            "model": "Two",
            "aliases": ["same alias"],
            "source_urls": ["https://other.example/specifications/two"],
            "liquidity_label": None,
        },
    ]
    _write_knowledge_base(knowledge_path, records)

    try:
        load_knowledge_base(knowledge_path)
    except Exception as error:
        assert "duplicate aliases" in str(error)
    else:
        raise AssertionError("Duplicate aliases must be rejected")


@pytest.mark.parametrize(
    "source_urls",
    [None, [], ["http://manufacturer.example/specifications/one"], ["not-a-url"]],
)
def test_knowledge_base_requires_secure_citation_urls(
    tmp_path: Path, source_urls: object
) -> None:
    knowledge_path = tmp_path / "knowledge.json"
    record: dict[str, object] = {
        "manufacturer": "Example",
        "product_line": "Business",
        "model": "One",
        "aliases": ["Example One"],
        "liquidity_label": None,
    }
    if source_urls is not None:
        record["source_urls"] = source_urls
    _write_knowledge_base(knowledge_path, [record])

    with pytest.raises(ConfigurationError, match="Invalid knowledge base"):
        load_knowledge_base(knowledge_path)


def test_knowledge_base_rejects_unsupported_schema_version(tmp_path: Path) -> None:
    knowledge_path = tmp_path / "knowledge.json"
    knowledge_path.write_text(
        json.dumps({"schema_version": "1", "records": []}), encoding="utf-8"
    )

    with pytest.raises(ConfigurationError, match="Invalid knowledge base"):
        load_knowledge_base(knowledge_path)


def _write_knowledge_base(path: Path, records: list[dict[str, object]]) -> None:
    path.write_text(json.dumps({"schema_version": "2", "records": records}), encoding="utf-8")
