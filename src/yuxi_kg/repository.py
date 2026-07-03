from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .models import Chunk


class SQLiteGraphRepository:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    file_id TEXT NOT NULL,
                    kb_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    start_char_pos INTEGER,
                    end_char_pos INTEGER,
                    graph_indexed INTEGER NOT NULL DEFAULT 0,
                    ent_ids TEXT,
                    extraction_result TEXT
                );

                CREATE TABLE IF NOT EXISTS graph_entities (
                    entity_id TEXT PRIMARY KEY,
                    kb_id TEXT NOT NULL,
                    normalized_name TEXT NOT NULL,
                    label TEXT NOT NULL,
                    name TEXT NOT NULL,
                    attributes TEXT,
                    UNIQUE(kb_id, normalized_name, label)
                );

                CREATE TABLE IF NOT EXISTS graph_entity_mentions (
                    entity_id TEXT NOT NULL,
                    kb_id TEXT NOT NULL,
                    file_id TEXT NOT NULL,
                    chunk_id TEXT NOT NULL,
                    PRIMARY KEY(entity_id, chunk_id)
                );

                CREATE TABLE IF NOT EXISTS graph_triples (
                    triple_id TEXT PRIMARY KEY,
                    kb_id TEXT NOT NULL,
                    source_entity_id TEXT NOT NULL,
                    target_entity_id TEXT NOT NULL,
                    relation_type TEXT NOT NULL,
                    content TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS graph_triple_mentions (
                    triple_id TEXT NOT NULL,
                    kb_id TEXT NOT NULL,
                    file_id TEXT NOT NULL,
                    chunk_id TEXT NOT NULL,
                    text TEXT,
                    extractor_type TEXT,
                    PRIMARY KEY(triple_id, chunk_id)
                );
                """
            )

    def upsert_chunks(self, kb_id: str, chunks: list[Chunk]) -> None:
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO chunks (
                    chunk_id, file_id, kb_id, chunk_index, content,
                    start_char_pos, end_char_pos, graph_indexed, extraction_result
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chunk_id) DO UPDATE SET
                    file_id = excluded.file_id,
                    kb_id = excluded.kb_id,
                    chunk_index = excluded.chunk_index,
                    content = excluded.content,
                    start_char_pos = excluded.start_char_pos,
                    end_char_pos = excluded.end_char_pos
                """,
                [
                    (
                        chunk.chunk_id,
                        chunk.file_id,
                        kb_id,
                        chunk.chunk_index,
                        chunk.content,
                        chunk.start_char_pos,
                        chunk.end_char_pos,
                        int(chunk.graph_indexed),
                        json.dumps(chunk.extraction_result, ensure_ascii=False) if chunk.extraction_result else None,
                    )
                    for chunk in chunks
                ],
            )

    def list_pending_chunks(self, kb_id: str, limit: int) -> list[Chunk]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM chunks
                WHERE kb_id = ? AND graph_indexed != 1
                ORDER BY rowid ASC
                LIMIT ?
                """,
                (kb_id, max(limit, 1)),
            ).fetchall()
        return [self._row_to_chunk(row) for row in rows]

    def update_extraction_result(self, chunk_id: str, extraction_result: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE chunks SET extraction_result = ? WHERE chunk_id = ?",
                (json.dumps(extraction_result, ensure_ascii=False), chunk_id),
            )

    def mark_graph_indexed(self, chunk_id: str, ent_ids: list[str]) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE chunks SET graph_indexed = 1, ent_ids = ? WHERE chunk_id = ?",
                (json.dumps(ent_ids, ensure_ascii=False), chunk_id),
            )

    def count_chunks(self, kb_id: str) -> int:
        return self._count("chunks", "kb_id = ?", (kb_id,))

    def count_pending_chunks(self, kb_id: str) -> int:
        return self._count("chunks", "kb_id = ? AND graph_indexed != 1", (kb_id,))

    def count_indexed_chunks(self, kb_id: str) -> int:
        return self._count("chunks", "kb_id = ? AND graph_indexed = 1", (kb_id,))

    def count_entities(self, kb_id: str) -> int:
        return self._count("graph_entities", "kb_id = ?", (kb_id,))

    def count_triples(self, kb_id: str) -> int:
        return self._count("graph_triples", "kb_id = ?", (kb_id,))

    def upsert_chunk_graph(
        self,
        *,
        kb_id: str,
        file_id: str,
        chunk_id: str,
        entities: list[dict[str, Any]],
        triples: list[dict[str, Any]],
    ) -> None:
        with self._connect() as conn:
            for entity in entities:
                conn.execute(
                    """
                    INSERT INTO graph_entities (
                        entity_id, kb_id, normalized_name, label, name, attributes
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(entity_id) DO UPDATE SET
                        name = excluded.name,
                        attributes = excluded.attributes
                    """,
                    (
                        entity["entity_id"],
                        kb_id,
                        entity["normalized_name"],
                        entity["label"],
                        entity["name"],
                        json.dumps(entity.get("attributes") or [], ensure_ascii=False),
                    ),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO graph_entity_mentions(entity_id, kb_id, file_id, chunk_id)
                    VALUES (?, ?, ?, ?)
                    """,
                    (entity["entity_id"], kb_id, file_id, chunk_id),
                )

            for triple in triples:
                conn.execute(
                    """
                    INSERT INTO graph_triples (
                        triple_id, kb_id, source_entity_id, target_entity_id, relation_type, content
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(triple_id) DO UPDATE SET
                        content = excluded.content,
                        relation_type = excluded.relation_type
                    """,
                    (
                        triple["triple_id"],
                        kb_id,
                        triple["source_entity_id"],
                        triple["target_entity_id"],
                        triple["relation_type"],
                        triple["content"],
                    ),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO graph_triple_mentions(
                        triple_id, kb_id, file_id, chunk_id, text, extractor_type
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        triple["triple_id"],
                        kb_id,
                        file_id,
                        chunk_id,
                        triple.get("text"),
                        triple.get("extractor_type"),
                    ),
                )

    def reset(self, kb_id: str, *, clear_extraction_result: bool) -> int:
        with self._connect() as conn:
            conn.execute("DELETE FROM graph_triple_mentions WHERE kb_id = ?", (kb_id,))
            conn.execute("DELETE FROM graph_entity_mentions WHERE kb_id = ?", (kb_id,))
            conn.execute("DELETE FROM graph_triples WHERE kb_id = ?", (kb_id,))
            conn.execute("DELETE FROM graph_entities WHERE kb_id = ?", (kb_id,))
            if clear_extraction_result:
                result = conn.execute(
                    """
                    UPDATE chunks
                    SET graph_indexed = 0, ent_ids = NULL, extraction_result = NULL
                    WHERE kb_id = ?
                    """,
                    (kb_id,),
                )
            else:
                result = conn.execute(
                    "UPDATE chunks SET graph_indexed = 0, ent_ids = NULL WHERE kb_id = ?",
                    (kb_id,),
                )
            return int(result.rowcount or 0)

    def _count(self, table: str, where_sql: str, params: tuple[Any, ...]) -> int:
        with self._connect() as conn:
            row = conn.execute(f"SELECT count(*) AS count FROM {table} WHERE {where_sql}", params).fetchone()
        return int(row["count"] if row else 0)

    def _row_to_chunk(self, row: sqlite3.Row) -> Chunk:
        extraction_result = json.loads(row["extraction_result"]) if row["extraction_result"] else None
        return Chunk(
            chunk_id=row["chunk_id"],
            file_id=row["file_id"],
            content=row["content"],
            chunk_index=row["chunk_index"],
            start_char_pos=row["start_char_pos"],
            end_char_pos=row["end_char_pos"],
            extraction_result=extraction_result,
            graph_indexed=bool(row["graph_indexed"]),
        )
