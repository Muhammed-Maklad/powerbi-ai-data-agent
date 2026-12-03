"""Business glossary convenience wrapper (re-exports the RAG module's
Glossary so callers can do `from ...knowledge import glossary`)."""
from .rag import Glossary, SimpleRAG, build_default_rag

__all__ = ["Glossary", "SimpleRAG", "build_default_rag"]
