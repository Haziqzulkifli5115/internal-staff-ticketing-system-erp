"""Turn text into embeddings (lists of 1536 numbers) for meaning-based search.

EMBED_PROVIDER=openai  -> OpenAI text-embedding-3-small through LangChain (as in the training projects)
EMBED_PROVIDER=fake    -> deterministic offline vectors, for tests: no cost, no internet
"""

import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from app.config import get_settings


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class FakeEmbedder:
    """Words are hashed into positions, so texts sharing words get similar vectors. Good enough for tests."""

    def __init__(self, dimensions: int):
        self.dimensions = dimensions

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
        for word in re.findall(r"[a-z0-9-]+", text.lower()):
            h = int(hashlib.md5(word.encode()).hexdigest(), 16)
            vec[h % self.dimensions] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._one(text)


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    if s.embed_provider == "fake":
        return FakeEmbedder(s.embed_dimensions)
    if s.embed_provider != "openai":
        raise ValueError(f"Unknown EMBED_PROVIDER {s.embed_provider!r} (use openai or fake)")
    if not s.openai_api_key.get_secret_value():
        raise ValueError("OPENAI_API_KEY is empty in .env")
    from langchain_openai import OpenAIEmbeddings
    return OpenAIEmbeddings(model=s.embed_model, dimensions=s.embed_dimensions,
                            api_key=s.openai_api_key.get_secret_value(),
                            chunk_size=100, max_retries=4, request_timeout=60)


def to_pgvector(vector: list[float]) -> str:
    """pgvector's text format; used with %s::vector in SQL."""
    return "[" + ",".join(f"{v:.7f}" for v in vector) + "]"
