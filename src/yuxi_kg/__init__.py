"""Standalone knowledge graph builder extracted from Yuxi."""

from .models import Chunk, GraphBuildConfig

__all__ = ["Chunk", "GraphBuildConfig", "KnowledgeGraphBuilder"]


def __getattr__(name: str):
    if name == "KnowledgeGraphBuilder":
        from .builder import KnowledgeGraphBuilder

        return KnowledgeGraphBuilder
    raise AttributeError(name)
