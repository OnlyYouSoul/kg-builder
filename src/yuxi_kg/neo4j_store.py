from __future__ import annotations

import os
import re
from collections.abc import Callable
from typing import Any

from neo4j import GraphDatabase

from .utils import logger

_SAFE_NEO4J_LABEL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def safe_neo4j_label(value: str) -> str:
    if not _SAFE_NEO4J_LABEL_RE.match(value or ""):
        raise ValueError(f"Invalid Neo4j label: {value}")
    return value


def neo4j_write(driver, query: Callable) -> Any:
    with driver.session() as session:
        return session.execute_write(query)


def neo4j_read(driver, cypher: str, **kwargs) -> list[dict[str, Any]]:
    with driver.session() as session:
        result = session.run(cypher, **kwargs)
        return [record.data() for record in result]


class Neo4jStore:
    def __init__(self):
        uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
        username = os.environ.get("NEO4J_USERNAME", "neo4j")
        password = os.environ.get("NEO4J_PASSWORD", "0123456789")
        self.driver = GraphDatabase.driver(uri, auth=(username, password))
        with self.driver.session() as session:
            session.run("RETURN 1")
        logger.info("Connected to Neo4j at %s", uri)

    def close(self) -> None:
        self.driver.close()

    def delete_graph(self, kb_id: str) -> None:
        label = safe_neo4j_label(kb_id)

        def query(tx):
            tx.run(f"MATCH (n:MilvusKB:`{label}`) DETACH DELETE n")

        neo4j_write(self.driver, query)

    async def query_nodes(
        self,
        kb_id: str,
        *,
        keyword: str = "",
        max_depth: int = 1,
        max_nodes: int = 50,
        exclude_chunk: bool = False,
    ) -> dict[str, Any]:
        label = safe_neo4j_label(kb_id)
        try:
            with self.driver.session() as session:
                result = session.run(
                    self._build_query(label, keyword, max_nodes, max_depth, exclude_chunk),
                    keyword=keyword,
                    limit=max_nodes,
                )
                return self._process_query_result(result, max_nodes, kb_id, exclude_chunk)
        except Exception as exc:
            logger.error("Neo4j graph query failed: %s", exc)
            return {"nodes": [], "edges": []}

    async def get_stats(self, kb_id: str) -> dict[str, Any]:
        label = safe_neo4j_label(kb_id)
        stats_cypher = f"""
        MATCH (n:MilvusKB:`{label}`)
        WITH count(n) AS node_count
        OPTIONAL MATCH (:MilvusKB:`{label}`)-[r]->(:MilvusKB:`{label}`)
        RETURN node_count, count(r) AS edge_count
        """
        label_cypher = f"""
        MATCH (n:Entity:MilvusKB:`{label}`)
        WITH n.label AS entity_label, count(*) AS count
        RETURN entity_label, count
        ORDER BY count DESC
        """
        with self.driver.session() as session:
            stats = session.run(stats_cypher).single()
            label_stats = session.run(label_cypher)
            return {
                "total_nodes": stats["node_count"] if stats else 0,
                "total_edges": stats["edge_count"] if stats else 0,
                "entity_types": [{"type": row["entity_label"], "count": row["count"]} for row in label_stats],
            }

    @staticmethod
    def _build_where(exclude_chunk: bool, keyword: str) -> str:
        clauses = []
        if exclude_chunk:
            clauses.append("NOT n:Chunk")
        if keyword and keyword != "*":
            clauses.append(
                "(toLower(coalesce(n.name, '')) CONTAINS toLower($keyword)"
                " OR toLower(coalesce(n.content_preview, '')) CONTAINS toLower($keyword)"
                " OR toLower(coalesce(n.chunk_id, '')) CONTAINS toLower($keyword))"
            )
        return "WHERE " + " AND ".join(clauses) if clauses else ""

    def _build_query(self, label: str, keyword: str, limit: int, max_depth: int, exclude_chunk: bool) -> str:
        where = self._build_where(exclude_chunk, keyword)
        m_exclude = " WHERE NOT m:Chunk" if exclude_chunk else ""
        if max_depth <= 0:
            return f"""
            MATCH (n:MilvusKB:`{label}`)
            {where}
            RETURN n AS h, null AS r, null AS t
            LIMIT $limit
            """
        return f"""
        MATCH (n:MilvusKB:`{label}`)
        {where}
        WITH n LIMIT $limit
        OPTIONAL MATCH (n)-[r]-(m:MilvusKB:`{label}`){m_exclude}
        RETURN n AS h, r AS r, m AS t
        LIMIT {limit * 10}
        """

    def _process_query_result(self, result, limit: int, kb_id: str, exclude_chunk: bool) -> dict[str, Any]:
        nodes = []
        edges = []
        node_ids = set()
        edge_ids = set()

        for record in result:
            for key in ("h", "t"):
                raw_node = record.get(key)
                if raw_node is None:
                    continue
                node = self._normalize_node(raw_node, kb_id)
                if not node or node["id"] in node_ids:
                    continue
                if exclude_chunk and node.get("type") == "Chunk":
                    continue
                nodes.append(node)
                node_ids.add(node["id"])
            raw_edge = record.get("r")
            if raw_edge is not None:
                edge = self._normalize_edge(raw_edge)
                if edge and edge["id"] not in edge_ids:
                    edges.append(edge)
                    edge_ids.add(edge["id"])
            if len(nodes) >= limit:
                break

        return {"nodes": nodes[:limit], "edges": edges[: limit * 2]}

    def _normalize_node(self, raw_node: Any, kb_id: str) -> dict[str, Any]:
        node_id = raw_node.element_id
        labels = list(raw_node.labels)
        properties = dict(raw_node.items())
        db_label = properties.get("kb_id") or kb_id
        filtered_labels = [label for label in labels if label not in {"MilvusKB", db_label}]
        entity_type = "Chunk" if "Chunk" in labels else properties.get("label", "Entity")
        name = properties.get("name") or properties.get("content_preview") or properties.get("chunk_id") or "Unknown"
        return {
            "id": node_id,
            "name": name,
            "original_id": node_id,
            "type": entity_type,
            "labels": filtered_labels,
            "properties": properties,
            "normalized": {"name": name, "type": entity_type, "source": "milvus"},
            "graph_type": "milvus",
        }

    def _normalize_edge(self, raw_edge: Any) -> dict[str, Any]:
        properties = dict(raw_edge.items())
        edge_type = properties.get("type") or raw_edge.type
        return {
            "id": raw_edge.element_id,
            "source_id": raw_edge.start_node.element_id,
            "target_id": raw_edge.end_node.element_id,
            "type": edge_type,
            "properties": properties,
            "normalized": {"type": edge_type, "direction": "directed"},
        }
