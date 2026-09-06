import json
from pathlib import Path

from ai_laptop_hunter.infrastructure.knowledge_base.json_file import load_knowledge_base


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
                "liquidity_label": "high",
            }
        ],
    )

    knowledge_base = load_knowledge_base(knowledge_path)

    match = knowledge_base.find_in_text("Selling an Example One laptop")
    assert match is not None
    assert match.model == "One"
    assert knowledge_base.find_in_text("Unknown device") is None


def test_knowledge_base_rejects_duplicate_aliases(tmp_path: Path) -> None:
    knowledge_path = tmp_path / "knowledge.json"
    records: list[dict[str, object]] = [
        {
            "manufacturer": "Example",
            "product_line": "Business",
            "model": "One",
            "aliases": ["Same Alias"],
            "liquidity_label": None,
        },
        {
            "manufacturer": "Other",
            "product_line": "Business",
            "model": "Two",
            "aliases": ["same alias"],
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


def _write_knowledge_base(path: Path, records: list[dict[str, object]]) -> None:
    path.write_text(json.dumps({"schema_version": "1", "records": records}), encoding="utf-8")
