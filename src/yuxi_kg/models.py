from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Chunk:
    chunk_id: str
    file_id: str
    content: str
    chunk_index: int = 0
    start_char_pos: int | None = None
    end_char_pos: int | None = None
    extraction_result: dict[str, Any] | None = None
    graph_indexed: bool = False


@dataclass(slots=True)
class GraphBuildConfig:
    kb_id: str
    model: str
    schema: str = ""
    model_params: dict[str, Any] = field(default_factory=dict)
    model_timeout: float = 180.0
    concurrency_count: int = 1
    enable_milvus: bool = False
    embedding_model: str | None = None
