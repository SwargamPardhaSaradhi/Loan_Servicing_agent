"""Local embedding helper using Sentence Transformers (with clear status reporting)."""

from __future__ import annotations

from functools import lru_cache
from backend.config import EMBEDDING_MODEL


@lru_cache(maxsize=1)
def get_embedding_model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(EMBEDDING_MODEL)


def embed_texts(texts: list[str]) -> list[list[float]]:
    model = get_embedding_model()
    vecs = model.encode(texts, normalize_embeddings=True)
    return [v.tolist() for v in vecs]
