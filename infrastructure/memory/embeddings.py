"""Embeddings for memory retrieval (Phase 5).

The embedder is an interface, because Chiro must stay free to run without a GPU,
without downloading large models, and without a paid embeddings API (spec 28).

``HashingEmbedder`` is the default: a deterministic bag-of-words hashing vector,
L2-normalized, with no model file and no network. It is not semantically deep, but
it is honest about what it is, it is instant, it costs nothing, and it makes
memory retrieval testable. A real embedding provider can be dropped in later by
implementing the same two-method interface.

Spec reference: sections 11, 27, 28.
"""

from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod

# Vector width used by the hashing embedder (and therefore by the DB column).
MEMORY_VECTOR_DIM = 64

_TOKEN = re.compile(r"[a-z0-9]+")


class Embedder(ABC):
    """Turns text into a fixed-width vector."""

    dim: int

    @abstractmethod
    def embed(self, text: str) -> list[float]:
        """Return the embedding for ``text``."""
        raise NotImplementedError


class HashingEmbedder(Embedder):
    """Deterministic hashing embedder (no model, no network, no cost)."""

    def __init__(self, dim: int = MEMORY_VECTOR_DIM) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for token in _TOKEN.findall((text or "").lower()):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            # Sign from a second slice keeps unrelated tokens from always adding up.
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            return vector
        return [value / norm for value in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Cosine similarity for the non-PostgreSQL fallback path."""
    if not left or not right:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)
