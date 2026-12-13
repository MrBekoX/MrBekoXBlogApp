"""Exact and near-duplicate query cache scoped to one tenant and article.

Repeated questions reuse a stored outcome only when the prompt version and
article hash match. A vector hit requires a caller-supplied embedding so the
cache itself does not make a paid embedding call. Entries expire.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

__all__ = ["QueryCache", "prompt_cache_key"]

_SPACE = re.compile(r"\s+")


def prompt_cache_key(*parts: str) -> str:
    """Stable id for the system-prompt prefix sent ahead of user data."""

    blob = "\n".join(parts).encode()
    return hashlib.sha256(blob).hexdigest()


def _normalize(question: str) -> str:
    return _SPACE.sub(" ", question.casefold()).strip()


def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


@dataclass
class _Entry:
    scope: str
    question: str
    payload: dict[str, object]
    expires_at: float
    vector: tuple[float, ...] | None


class QueryCache:
    """TTL cache. Lookup never crosses tenant or article scope."""

    def __init__(self, *, ttl_seconds: float = 600.0, clock: Callable[[], float] | None = None) -> None:
        self._ttl = ttl_seconds
        self._clock = clock or time.monotonic
        self._items: list[_Entry] = []

    def store(
        self,
        *,
        scope: str,
        question: str,
        payload: dict[str, object],
        vector: tuple[float, ...] | None = None,
    ) -> None:
        now = self._clock()
        self._items = [item for item in self._items if item.expires_at > now]
        self._items.append(_Entry(
            scope=scope,
            question=_normalize(question),
            payload=payload,
            expires_at=now + self._ttl,
            vector=vector,
        ))

    def lookup(
        self,
        *,
        scope: str,
        question: str,
        vector: tuple[float, ...] | None = None,
        similarity: float = 0.98,
    ) -> dict[str, object] | None:
        now = self._clock()
        normalized = _normalize(question)
        best: _Entry | None = None
        best_score = 0.0
        for item in self._items:
            if item.expires_at <= now or item.scope != scope:
                continue
            if item.question == normalized:
                return item.payload
            if vector is not None and item.vector is not None:
                score = _cosine(vector, item.vector)
                if score >= similarity and score > best_score:
                    best = item
                    best_score = score
        return None if best is None else best.payload
