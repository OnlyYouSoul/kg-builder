from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from .extractors import GraphExtractor, GraphExtractorFactory, normalize_extraction_result
from .graph_utils import (
    build_graph_payload,
    compute_entity_id,
    compute_triple_id,
    cypher_merge_chunk,
    cypher_merge_entity_mention,
    cypher_merge_relation,
    normalize_entity_name,
)
from .models import Chunk, GraphBuildConfig
from .neo4j_store import Neo4jStore, neo4j_write, safe_neo4j_label
from .repository import SQLiteGraphRepository
from .utils import hashstr, logger
from .vector_store import MilvusGraphVectorStore


class KnowledgeGraphBuilder:
    def __init__(
        self,
        *,
        config: GraphBuildConfig,
        repository: SQLiteGraphRepository,
        neo4j_store: Neo4jStore | None = None,
        vector_store: MilvusGraphVectorStore | None = None,
    ):
        self.config = config
        self.repository = repository
        self.neo4j_store = neo4j_store or Neo4jStore()
        self.vector_store = vector_store
        if config.enable_milvus and self.vector_store is None:
            self.vector_store = MilvusGraphVectorStore()

    async def ingest_chunks(self, chunks: list[Chunk]) -> None:
        self.repository.upsert_chunks(self.config.kb_id, chunks)

    async def build_pending_chunks(self, *, batch_size: int = 20) -> dict[str, Any]:
        extractor = self._create_extractor()
        total_pending = self.repository.count_pending_chunks(self.config.kb_id)
        processed = 0
        failed = 0
        failed_chunk_ids: set[str] = set()
        write_lock = asyncio.Lock()

        while True:
            chunks = self.repository.list_pending_chunks(self.config.kb_id, batch_size)
            unprocessed = [chunk for chunk in chunks if chunk.chunk_id not in failed_chunk_ids]
            if not unprocessed:
                break

            queue: asyncio.Queue[Chunk] = asyncio.Queue()
            for chunk in unprocessed:
                queue.put_nowait(chunk)

            async def worker() -> None:
                nonlocal processed, failed
                while True:
                    try:
                        chunk = queue.get_nowait()
                    except asyncio.QueueEmpty:
                        return
                    try:
                        extraction_result = await self._get_chunk_extraction_result(chunk, extractor)
                        async with write_lock:
                            entities, triples = await asyncio.to_thread(
                                self.write_chunk_graph,
                                self.config.kb_id,
                                chunk,
                                extraction_result,
                            )
                            self.repository.upsert_chunk_graph(
                                kb_id=self.config.kb_id,
                                file_id=chunk.file_id,
                                chunk_id=chunk.chunk_id,
                                entities=entities,
                                triples=triples,
                            )
                            if self.vector_store and self.config.embedding_model:
                                await self.vector_store.insert_missing_graph_records(
                                    kb_id=self.config.kb_id,
                                    embedding_model=self.config.embedding_model,
                                    entities=entities,
                                    triples=triples,
                                )
                            self.repository.mark_graph_indexed(
                                chunk.chunk_id,
                                ent_ids=[entity["entity_id"] for entity in entities],
                            )
                        processed += 1
                        logger.info("Indexed chunk %s (%s/%s)", chunk.chunk_id, processed + failed, total_pending)
                    except Exception as exc:
                        logger.error("Chunk graph build failed chunk_id=%s: %s", chunk.chunk_id, exc)
                        failed_chunk_ids.add(chunk.chunk_id)
                        failed += 1
                    finally:
                        queue.task_done()

            worker_count = min(self._worker_count(), len(unprocessed))
            workers = [asyncio.create_task(worker()) for _ in range(worker_count)]
            try:
                await asyncio.gather(*workers)
            except Exception:
                for task in workers:
                    task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                raise

        remaining = self.repository.count_pending_chunks(self.config.kb_id)
        return {"kb_id": self.config.kb_id, "success": processed, "failed": failed, "remaining": remaining}

    def status(self) -> dict[str, Any]:
        return {
            "kb_id": self.config.kb_id,
            "total_chunks": self.repository.count_chunks(self.config.kb_id),
            "pending_chunks": self.repository.count_pending_chunks(self.config.kb_id),
            "indexed_chunks": self.repository.count_indexed_chunks(self.config.kb_id),
            "entity_count": self.repository.count_entities(self.config.kb_id),
            "relationship_count": self.repository.count_triples(self.config.kb_id),
        }

    def reset(self, *, clear_extraction_result: bool = True, clear_milvus: bool = False) -> dict[str, Any]:
        self.neo4j_store.delete_graph(self.config.kb_id)
        reset_chunks = self.repository.reset(self.config.kb_id, clear_extraction_result=clear_extraction_result)
        if clear_milvus and self.vector_store:
            self.vector_store.drop_graph_collections(self.config.kb_id)
        return {
            "status": "success",
            "reset_chunks": reset_chunks,
            "clear_extraction_result": clear_extraction_result,
            "clear_milvus": clear_milvus,
        }

    async def _get_chunk_extraction_result(self, chunk: Chunk, extractor: GraphExtractor) -> dict[str, Any]:
        if chunk.extraction_result:
            return normalize_extraction_result(chunk.extraction_result, extractor.extractor_type)
        extraction_result = await extractor.extract(
            chunk.content,
            chunk_metadata={
                "kb_id": self.config.kb_id,
                "chunk_id": chunk.chunk_id,
                "file_id": chunk.file_id,
                "chunk_index": chunk.chunk_index,
            },
        )
        normalized_result = normalize_extraction_result(extraction_result, extractor.extractor_type)
        self.repository.update_extraction_result(chunk.chunk_id, normalized_result)
        return normalized_result

    def write_chunk_graph(
        self,
        kb_id: str,
        chunk: Chunk,
        normalized_result: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        label = safe_neo4j_label(kb_id)
        graph_payload = build_graph_payload(normalized_result)
        relation_extractor_type = graph_payload["metadata"].get("extractor_type", "unknown")
        entities = graph_payload["entities"]
        relations = graph_payload["relations"]
        entity_by_id = {entity["id"]: entity for entity in entities}
        entity_records = self._build_entity_records(kb_id, entities)
        entity_record_by_local_id = {
            entity["id"]: record for entity, record in zip(entities, entity_records, strict=True)
        }
        triple_records = self._build_triple_records(kb_id, relations, entity_record_by_local_id, graph_payload)
        content_preview = (chunk.content or "")[:300]
        merge_chunk_cypher = cypher_merge_chunk(label)
        merge_entity_cypher = cypher_merge_entity_mention(label)
        merge_relation_cypher = cypher_merge_relation(label)

        def query(tx):
            tx.run(
                merge_chunk_cypher,
                chunk_id=chunk.chunk_id,
                file_id=chunk.file_id,
                kb_id=kb_id,
                chunk_index=chunk.chunk_index,
                content_preview=content_preview,
                start_char_pos=chunk.start_char_pos,
                end_char_pos=chunk.end_char_pos,
            )

            for entity in entities:
                entity_record = entity_record_by_local_id[entity["id"]]
                tx.run(
                    merge_entity_cypher,
                    chunk_id=chunk.chunk_id,
                    file_id=chunk.file_id,
                    kb_id=kb_id,
                    entity_id=entity_record["entity_id"],
                    normalized_name=normalize_entity_name(entity["text"]),
                    entity_label=entity.get("label") or "Entity",
                    name=entity["text"],
                    attributes=json.dumps(entity.get("attributes") or [], ensure_ascii=False),
                )

            for relation in relations:
                source = entity_by_id[relation["source"]]
                target = entity_by_id[relation["target"]]
                source_record = entity_record_by_local_id[relation["source"]]
                target_record = entity_record_by_local_id[relation["target"]]
                relation_type = relation.get("label") or "RELATED_TO"
                triple_id = compute_triple_id(
                    kb_id,
                    source_record["normalized_name"],
                    source_record["label"],
                    relation_type,
                    target_record["normalized_name"],
                    target_record["label"],
                )
                tx.run(
                    merge_relation_cypher,
                    kb_id=kb_id,
                    chunk_id=chunk.chunk_id,
                    file_id=chunk.file_id,
                    source_name=normalize_entity_name(source["text"]),
                    source_label=source.get("label") or "Entity",
                    target_name=normalize_entity_name(target["text"]),
                    target_label=target.get("label") or "Entity",
                    relation_type=relation_type,
                    triple_id=triple_id,
                    text=relation["text"],
                    extractor_type=relation_extractor_type,
                )

        neo4j_write(self.neo4j_store.driver, query)
        return entity_records, triple_records

    def _build_entity_records(self, kb_id: str, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
        records = []
        for entity in entities:
            label = entity.get("label") or "Entity"
            normalized_name = normalize_entity_name(entity["text"])
            entity_id = compute_entity_id(kb_id, normalized_name, label)
            records.append(
                {
                    "entity_id": entity_id,
                    "kb_id": kb_id,
                    "normalized_name": normalized_name,
                    "label": label,
                    "name": entity["text"],
                    "attributes": entity.get("attributes") or [],
                    "content": normalized_name,
                }
            )
        return records

    def _build_triple_records(
        self,
        kb_id: str,
        relations: list[dict[str, Any]],
        entity_record_by_local_id: dict[str, dict[str, Any]],
        graph_payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        records = []
        seen_triple_ids: set[str] = set()
        extractor_type = graph_payload["metadata"].get("extractor_type", "unknown")
        for relation in relations:
            source_record = entity_record_by_local_id[relation["source"]]
            target_record = entity_record_by_local_id[relation["target"]]
            relation_type = relation.get("label") or "RELATED_TO"
            triple_id = compute_triple_id(
                kb_id,
                source_record["normalized_name"],
                source_record["label"],
                relation_type,
                target_record["normalized_name"],
                target_record["label"],
            )
            if triple_id in seen_triple_ids:
                continue
            seen_triple_ids.add(triple_id)
            content = f"{source_record['normalized_name']} -> {relation_type} -> {target_record['normalized_name']}"
            records.append(
                {
                    "triple_id": triple_id,
                    "kb_id": kb_id,
                    "source_entity_id": source_record["entity_id"],
                    "target_entity_id": target_record["entity_id"],
                    "relation_type": relation_type,
                    "content": content,
                    "text": relation["text"],
                    "extractor_type": extractor_type,
                }
            )
        return records

    def _create_extractor(self) -> GraphExtractor:
        return GraphExtractorFactory.create(
            "llm",
            {
                "model": self.config.model,
                "schema": self.config.schema,
                "timeout": self.config.model_timeout,
                "model_params": self.config.model_params,
                "concurrency_count": self.config.concurrency_count,
            },
        )

    def _worker_count(self) -> int:
        return max(1, min(int(self.config.concurrency_count or 1), 1000))


def load_jsonl_chunks(path: str | Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    with Path(path).open("r", encoding="utf-8") as file:
        for index, line in enumerate(file):
            if not line.strip():
                continue
            data = json.loads(line)
            content = str(data["content"])
            chunks.append(
                Chunk(
                    chunk_id=str(data.get("chunk_id") or hashstr(f"{path}:{index}:{content}")),
                    file_id=str(data.get("file_id") or Path(path).stem),
                    content=content,
                    chunk_index=int(data.get("chunk_index") or index),
                    start_char_pos=data.get("start_char_pos"),
                    end_char_pos=data.get("end_char_pos"),
                    extraction_result=data.get("extraction_result"),
                )
            )
    return chunks
