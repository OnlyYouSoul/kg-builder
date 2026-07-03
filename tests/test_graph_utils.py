from __future__ import annotations

from yuxi_kg.graph_utils import build_graph_payload, compute_entity_id, normalize_entity_name


def test_compute_entity_id_is_stable():
    assert compute_entity_id("kb", "alice", "Person") == compute_entity_id("kb", "alice", "Person")
    assert compute_entity_id("kb", "alice", "Person") != compute_entity_id("kb", "alice", "Company")


def test_build_graph_payload_deduplicates_relation_entities():
    payload = build_graph_payload(
        {
            "entities": [{"text": "Alice", "label": "Person"}],
            "relations": [
                {
                    "source": {"text": " alice ", "label": "Person"},
                    "target": {"text": "Acme", "label": "Company"},
                    "text": "Alice works at Acme",
                    "label": "WORKS_AT",
                }
            ],
            "metadata": {"extractor_type": "llm"},
        }
    )

    assert len(payload["entities"]) == 2
    assert payload["relations"][0]["source"] == "e1"
    assert payload["relations"][0]["target"] == "e2"


def test_normalize_entity_name():
    assert normalize_entity_name("  A   B  ") == "a b"
