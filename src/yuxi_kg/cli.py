from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv

from .builder import KnowledgeGraphBuilder, load_jsonl_chunks
from .input_loader import load_input_chunks
from .models import GraphBuildConfig
from .neo4j_store import Neo4jStore
from .repository import SQLiteGraphRepository

app = typer.Typer(help="Standalone Yuxi knowledge graph builder")


def _builder(
    *,
    kb_id: str,
    db_path: Path,
    model: str | None,
    schema: str,
    model_timeout: float | None,
    concurrency: int,
    enable_milvus: bool,
    embedding_model: str | None,
) -> KnowledgeGraphBuilder:
    load_dotenv()
    config = GraphBuildConfig(
        kb_id=kb_id,
        model=model or os.getenv("KG_LLM_MODEL") or "gpt-4.1-mini",
        schema=schema,
        model_timeout=model_timeout or _env_float("KG_LLM_TIMEOUT", 180.0),
        concurrency_count=concurrency,
        enable_milvus=enable_milvus,
        embedding_model=embedding_model or os.getenv("KG_EMBEDDING_MODEL") or "text-embedding-3-small",
    )
    return KnowledgeGraphBuilder(config=config, repository=SQLiteGraphRepository(db_path))


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if not value:
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise typer.BadParameter(f"{name} must be a number") from exc


@app.command()
def build_jsonl(
    path: Annotated[Path, typer.Argument(help="JSONL chunk file")],
    kb_id: Annotated[str, typer.Option(help="Knowledge base id used as Neo4j label suffix")],
    db_path: Annotated[Path, typer.Option(help="SQLite metadata path")] = Path("data/kg.sqlite"),
    model: Annotated[str | None, typer.Option(help="OpenAI-compatible chat model")] = None,
    schema: Annotated[str, typer.Option(help="Entity/relation schema constraint")] = "",
    model_timeout: Annotated[float | None, typer.Option(help="LLM request timeout in seconds")] = None,
    batch_size: Annotated[int, typer.Option(min=1, max=200)] = 20,
    concurrency: Annotated[int, typer.Option(min=1, max=1000)] = 1,
    enable_milvus: Annotated[bool, typer.Option(help="Write entity/triple vectors to Milvus")] = False,
    embedding_model: Annotated[str | None, typer.Option(help="OpenAI-compatible embedding model")] = None,
):
    builder = _builder(
        kb_id=kb_id,
        db_path=db_path,
        model=model,
        schema=schema,
        model_timeout=model_timeout,
        concurrency=concurrency,
        enable_milvus=enable_milvus,
        embedding_model=embedding_model,
    )
    chunks = load_jsonl_chunks(path)
    if not chunks:
        raise typer.BadParameter("No chunks found in JSONL input")
    asyncio.run(builder.ingest_chunks(chunks))
    result = asyncio.run(builder.build_pending_chunks(batch_size=batch_size))
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command()
def build_file(
    path: Annotated[Path, typer.Argument(help="File or directory: PDF, text, Word, Excel, Markdown, HTML")],
    kb_id: Annotated[str, typer.Option(help="Knowledge base id used as Neo4j label suffix")],
    db_path: Annotated[Path, typer.Option(help="SQLite metadata path")] = Path("data/kg.sqlite"),
    model: Annotated[str | None, typer.Option(help="OpenAI-compatible chat model")] = None,
    schema: Annotated[str, typer.Option(help="Entity/relation schema constraint")] = "",
    model_timeout: Annotated[float | None, typer.Option(help="LLM request timeout in seconds")] = None,
    max_chars: Annotated[int, typer.Option(help="Maximum chars per simple text chunk")] = 1600,
    batch_size: Annotated[int, typer.Option(min=1, max=200)] = 20,
    concurrency: Annotated[int, typer.Option(min=1, max=1000)] = 1,
    enable_milvus: Annotated[bool, typer.Option(help="Write entity/triple vectors to Milvus")] = False,
    embedding_model: Annotated[str | None, typer.Option(help="OpenAI-compatible embedding model")] = None,
):
    builder = _builder(
        kb_id=kb_id,
        db_path=db_path,
        model=model,
        schema=schema,
        model_timeout=model_timeout,
        concurrency=concurrency,
        enable_milvus=enable_milvus,
        embedding_model=embedding_model,
    )
    chunks = load_input_chunks(path, max_chars=max_chars)
    if not chunks:
        raise typer.BadParameter("No supported input files found")
    asyncio.run(builder.ingest_chunks(chunks))
    result = asyncio.run(builder.build_pending_chunks(batch_size=batch_size))
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command()
def status(
    kb_id: Annotated[str, typer.Option(help="Knowledge base id")],
    db_path: Annotated[Path, typer.Option(help="SQLite metadata path")] = Path("data/kg.sqlite"),
):
    repository = SQLiteGraphRepository(db_path)
    config = GraphBuildConfig(kb_id=kb_id, model=os.getenv("KG_LLM_MODEL") or "gpt-4.1-mini")
    builder = KnowledgeGraphBuilder(config=config, repository=repository)
    typer.echo(json.dumps(builder.status(), ensure_ascii=False, indent=2))


@app.command()
def query(
    kb_id: Annotated[str, typer.Option(help="Knowledge base id")],
    keyword: Annotated[str, typer.Option(help="Node keyword, or * for all")] = "*",
    max_depth: Annotated[int, typer.Option(min=0, max=5)] = 1,
    max_nodes: Annotated[int, typer.Option(min=1, max=1000)] = 50,
    exclude_chunk: Annotated[bool, typer.Option(help="Hide Chunk nodes")] = False,
):
    load_dotenv()
    store = Neo4jStore()
    result = asyncio.run(
        store.query_nodes(kb_id, keyword=keyword, max_depth=max_depth, max_nodes=max_nodes, exclude_chunk=exclude_chunk)
    )
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command()
def stats(kb_id: Annotated[str, typer.Option(help="Knowledge base id")]):
    load_dotenv()
    store = Neo4jStore()
    result = asyncio.run(store.get_stats(kb_id))
    typer.echo(json.dumps(result, ensure_ascii=False, indent=2))


@app.command()
def reset(
    kb_id: Annotated[str, typer.Option(help="Knowledge base id")],
    db_path: Annotated[Path, typer.Option(help="SQLite metadata path")] = Path("data/kg.sqlite"),
    clear_extraction_result: Annotated[bool, typer.Option(help="Clear cached LLM extraction results")] = True,
    clear_milvus: Annotated[bool, typer.Option(help="Drop Milvus graph collections")] = False,
):
    builder = _builder(
        kb_id=kb_id,
        db_path=db_path,
        model=None,
        schema="",
        model_timeout=None,
        concurrency=1,
        enable_milvus=clear_milvus,
        embedding_model=None,
    )
    typer.echo(json.dumps(builder.reset(clear_extraction_result=clear_extraction_result, clear_milvus=clear_milvus)))
