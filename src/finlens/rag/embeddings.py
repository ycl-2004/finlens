"""Pluggable embedding providers: local fastembed (BAAI/bge-small-en-v1.5), OpenAI, and offline hash."""

from __future__ import annotations

import hashlib
import math
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import numpy as np
from openai import OpenAI

from finlens.config import Settings

_WORD_RE = re.compile(r"[a-z0-9]+")
# Excerpts per call of the local model. Each batch is padded to its longest text, so memory grows
# with the batch: fastembed's default of 256 took 5 GB for filing text and ran at half the speed.
_LOCAL_BATCH_SIZE = 8


class EmbeddingProvider(Protocol):
    """Contract for generating dense embedding vectors for SEC chunks and queries."""

    @property
    def dimension(self) -> int: ...

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, query: str) -> list[float]: ...


class DeterministicHashEmbedder:
    """Zero-dependency deterministic feature-hashing embedder for instant offline unit tests."""

    def __init__(self, dimension: int = 384) -> None:
        self._dim = dimension

    @property
    def dimension(self) -> int:
        return self._dim

    def _encode_one(self, text: str) -> list[float]:
        vec = np.zeros(self._dim, dtype=np.float64)
        tokens = _WORD_RE.findall(text.lower())
        if not tokens:
            return vec.tolist()
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self._dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = float(math.sqrt(float(np.dot(vec, vec))))
        if norm > 0.0:
            vec /= norm
        return [round(float(v), 8) for v in vec]

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._encode_one(t) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._encode_one(query)


class LocalFastEmbedProvider:
    """Zero-cost local ONNX embedding provider defaulting to BAAI/bge-small-en-v1.5 (384-dim)."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", dimension: int = 384) -> None:
        self._model_name = model_name
        self._dim = dimension
        self._model: object | None = None
        self._load_lock = threading.Lock()

    @property
    def dimension(self) -> int:
        return self._dim

    def _get_model(self) -> object:
        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    from fastembed import TextEmbedding

                    # The library's default is the temp folder, which the system empties
                    self._model = TextEmbedding(
                        model_name=self._model_name,
                        cache_dir=str(Path.home() / ".cache" / "fastembed"),
                    )
        return self._model

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        # fastembed TextEmbedding.embed yields numpy arrays
        raw_vecs = list(
            model.embed(list(texts), batch_size=_LOCAL_BATCH_SIZE)  # type: ignore[attr-defined]
        )
        return [[float(x) for x in v.tolist()] for v in raw_vecs]

    def embed_query(self, query: str) -> list[float]:
        vecs = self.embed_texts([query])
        return vecs[0] if vecs else [0.0] * self._dim


class OpenAIEmbeddingProvider:
    """OpenAI-compatible cloud embedding adapter (optional when EMBEDDING_PROVIDER=openai)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "text-embedding-3-small",
        dimension: int = 384,
    ) -> None:
        if not api_key.strip():
            raise ValueError("EMBEDDING_API_KEY is required when EMBEDDING_PROVIDER=openai.")
        self._client = OpenAI(api_key=api_key, base_url=base_url)
        self._model = model
        self._dim = dimension

    @property
    def dimension(self) -> int:
        return self._dim

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        resp = self._client.embeddings.create(
            model=self._model,
            input=list(texts),
            dimensions=self._dim,
        )
        return [[float(x) for x in item.embedding] for item in resp.data]

    def embed_query(self, query: str) -> list[float]:
        vecs = self.embed_texts([query])
        return vecs[0] if vecs else [0.0] * self._dim


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Factory creating the configured local or cloud embedding provider."""
    if settings.embedding_provider == "openai":
        return OpenAIEmbeddingProvider(
            api_key=settings.embedding_api_key,
            base_url=settings.embedding_base_url,
            model=settings.embedding_model,
            dimension=settings.embedding_dim,
        )
    return LocalFastEmbedProvider(
        model_name=settings.embedding_model,
        dimension=settings.embedding_dim,
    )
