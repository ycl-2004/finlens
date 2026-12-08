"""Section-aware SEC filing chunking, embeddings, and hybrid RRF retrieval."""

from finlens.rag.chunker import chunk_filing_document
from finlens.rag.embeddings import (
    DeterministicHashEmbedder,
    EmbeddingProvider,
    LocalFastEmbedProvider,
    OpenAIEmbeddingProvider,
    create_embedding_provider,
)
from finlens.rag.retriever import HybridFilingRetriever, reciprocal_rank_fusion

__all__ = [
    "DeterministicHashEmbedder",
    "EmbeddingProvider",
    "HybridFilingRetriever",
    "LocalFastEmbedProvider",
    "OpenAIEmbeddingProvider",
    "chunk_filing_document",
    "create_embedding_provider",
    "reciprocal_rank_fusion",
]
