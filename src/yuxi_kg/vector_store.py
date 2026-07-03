from __future__ import annotations

import os
from typing import Any

from .graph_utils import graph_entity_collection_name, graph_triple_collection_name
from .utils import logger

VECTOR_METRIC_TYPE = "COSINE"


class MilvusGraphVectorStore:
    def __init__(self):
        try:
            from pymilvus import Collection, CollectionSchema, DataType, FieldSchema, connections, utility
        except ImportError as exc:
            raise RuntimeError("Install with `pip install -e .[milvus]` to enable Milvus") from exc

        self.Collection = Collection
        self.CollectionSchema = CollectionSchema
        self.DataType = DataType
        self.FieldSchema = FieldSchema
        self.utility = utility
        self.alias = "default"
        self.uri = os.getenv("MILVUS_URI") or "http://localhost:19530"
        self.token = os.getenv("MILVUS_TOKEN") or ""
        if not connections.has_connection(self.alias):
            connections.connect(alias=self.alias, uri=self.uri, token=self.token)

    async def insert_missing_graph_records(
        self,
        *,
        kb_id: str,
        embedding_model: str,
        entities: list[dict[str, Any]],
        triples: list[dict[str, Any]],
    ) -> None:
        if not entities and not triples:
            return
        entity_collection = await self._get_or_create_collection(graph_entity_collection_name(kb_id), embedding_model)
        triple_collection = await self._get_or_create_collection(
            graph_triple_collection_name(kb_id),
            embedding_model,
            include_endpoints=True,
        )
        existing_entity_ids = self._query_existing_ids(entity_collection, [entity["entity_id"] for entity in entities])
        existing_triple_ids = self._query_existing_ids(triple_collection, [triple["triple_id"] for triple in triples])
        missing_entities = [entity for entity in entities if entity["entity_id"] not in existing_entity_ids]
        missing_triples = [triple for triple in triples if triple["triple_id"] not in existing_triple_ids]
        client = self._openai_client()

        if missing_entities:
            embeddings = await self._embed(client, embedding_model, [entity["content"] for entity in missing_entities])
            entity_collection.insert(
                [
                    [entity["entity_id"] for entity in missing_entities],
                    [entity["content"] for entity in missing_entities],
                    embeddings,
                ]
            )
        if missing_triples:
            embeddings = await self._embed(client, embedding_model, [triple["content"] for triple in missing_triples])
            triple_collection.insert(
                [
                    [triple["triple_id"] for triple in missing_triples],
                    [triple["content"] for triple in missing_triples],
                    [triple["source_entity_id"] for triple in missing_triples],
                    [triple["target_entity_id"] for triple in missing_triples],
                    embeddings,
                ]
            )

    def drop_graph_collections(self, kb_id: str) -> None:
        for collection_name in [graph_entity_collection_name(kb_id), graph_triple_collection_name(kb_id)]:
            if self.utility.has_collection(collection_name, using=self.alias):
                self.utility.drop_collection(collection_name, using=self.alias)
                logger.info("Dropped Milvus collection %s", collection_name)

    async def _get_or_create_collection(self, name: str, embedding_model: str, include_endpoints: bool = False):
        if self.utility.has_collection(name, using=self.alias):
            return self.Collection(name=name, using=self.alias)
        dimension = await self._embedding_dimension(embedding_model)
        fields = [
            self.FieldSchema(name="id", dtype=self.DataType.VARCHAR, max_length=100, is_primary=True),
            self.FieldSchema(name="content", dtype=self.DataType.VARCHAR, max_length=65535),
        ]
        if include_endpoints:
            fields.extend(
                [
                    self.FieldSchema(name="source_id", dtype=self.DataType.VARCHAR, max_length=100),
                    self.FieldSchema(name="target_id", dtype=self.DataType.VARCHAR, max_length=100),
                ]
            )
        fields.append(self.FieldSchema(name="embedding", dtype=self.DataType.FLOAT_VECTOR, dim=dimension))
        collection = self.Collection(
            name=name,
            schema=self.CollectionSchema(fields=fields, description=f"Yuxi KG collection {name}"),
            using=self.alias,
        )
        collection.create_index(
            "embedding",
            {"metric_type": VECTOR_METRIC_TYPE, "index_type": "IVF_FLAT", "params": {"nlist": 1024}},
        )
        return collection

    async def _embedding_dimension(self, model: str) -> int:
        client = self._openai_client()
        embeddings = await self._embed(client, model, ["dimension probe"])
        return len(embeddings[0])

    def _openai_client(self):
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise RuntimeError("Install project dependencies to use Milvus embeddings") from exc
        return AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url=os.getenv("OPENAI_BASE_URL") or None)

    async def _embed(self, client, model: str, texts: list[str]) -> list[list[float]]:
        response = await client.embeddings.create(model=model, input=texts)
        return [item.embedding for item in response.data]

    def _query_existing_ids(self, collection, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        collection.load()
        existing_ids: set[str] = set()
        for start in range(0, len(ids), 1000):
            batch = ids[start : start + 1000]
            quoted_ids = ", ".join(f'"{item}"' for item in batch)
            rows = collection.query(expr=f"id in [{quoted_ids}]", output_fields=["id"])
            existing_ids.update(row["id"] for row in rows)
        return existing_ids
