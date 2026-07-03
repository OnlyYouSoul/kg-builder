from __future__ import annotations

import pytest

from yuxi_kg.extractors import GraphExtractorFactory, LLMGraphExtractor, normalize_extraction_result


def test_normalize_extraction_result_accepts_nested_relation_entities():
    result = normalize_extraction_result(
        {
            "relations": [
                {
                    "source": {"text": "张三", "label": "Person", "attributes": [{"text": "工程师", "label": "职业"}]},
                    "target": {"text": "甲公司", "label": "Organization"},
                    "text": "张三任职于甲公司",
                    "label": "WORKS_AT",
                }
            ]
        },
        "llm",
    )

    assert [entity["text"] for entity in result["entities"]] == ["张三", "甲公司"]
    assert result["relations"][0]["source"]["text"] == "张三"
    assert result["relations"][0]["target"]["label"] == "Organization"
    assert result["metadata"] == {"extractor_type": "llm", "schema_version": 1}


def test_normalize_extraction_result_merges_duplicate_entities_by_name_and_label():
    result = normalize_extraction_result(
        {
            "entities": [
                {"id": "a", "text": " Alice ", "label": "Person", "attributes": [{"text": "CEO", "label": "Role"}]},
                {"id": "b", "text": "alice", "label": "Person", "attributes": [{"text": "CTO", "label": "Role"}]},
            ],
            "relations": [{"source": "a", "target": "b", "text": "same person", "label": "SAME_AS"}],
        },
        "llm",
    )

    assert len(result["entities"]) == 1
    assert len(result["entities"][0]["attributes"]) == 2


def test_llm_graph_extractor_rejects_custom_prompt():
    extractor = LLMGraphExtractor({"model": "test-model", "prompt": "custom"})
    with pytest.raises(ValueError):
        extractor.validate_options()


def test_graph_extractor_factory_supports_only_llm():
    assert GraphExtractorFactory.supported_types() == ["llm"]
    with pytest.raises(ValueError):
        GraphExtractorFactory.create("spacy", {"model": "zh_core_web_sm"})
