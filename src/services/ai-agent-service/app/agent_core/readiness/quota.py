"""Sliding-window request and token quotas for user, IP, and global scopes.

The in-memory window is the single-process gate. PostgreSQL is the shared
window when more than one worker admits jobs. Rejected calls still count so
a retry storm cannot reset the window.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from ..errors import AgentErrorCode, PortError

__all__ = ["MemoryQuota", "PostgresQuota", "QuotaDecision"]

_SCHEMA = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


@dataclass(frozen=True)
class QuotaDecision:
    key: str
    requests: int
    tokens: int


class MemoryQuota:
    """Process-local sliding window keyed by scope."""

    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._events: dict[str, list[tuple[float, int, int]]] = {}

    async def consume(
        self,
        key: str,
        *,
        requests: int,
        tokens: int,
        window_seconds: float,
        request_limit: int,
        token_limit: int,
    ) -> QuotaDecision:
        now = self._clock()
        kept = [item for item in self._events.get(key, []) if now - item[0] < window_seconds]
        used_requests = sum(item[1] for item in kept) + requests
        used_tokens = sum(item[2] for item in kept) + tokens
        if used_requests > request_limit or used_tokens > token_limit:
            self._events[key] = kept
            raise PortError(
                AgentErrorCode.BUDGET_EXHAUSTED,
                "İstek veya token kotası aşıldı.",
                port="ReadinessGate",
            )
        kept.append((now, requests, tokens))
        self._events[key] = kept
        return QuotaDecision(key=key, requests=used_requests, tokens=used_tokens)


class PostgresQuota:
    """Shared sliding window stored in agent.readiness_counters."""

    def __init__(self, pool: object, schema: str = "agent") -> None:
        if _SCHEMA.fullmatch(schema) is None:
            raise PortError(AgentErrorCode.CONFIG_ERROR, "Agent DB schema adı geçersiz.", port="ReadinessGate")
        self._pool = pool
        self._schema = schema

    async def consume(
        self,
        key: str,
        *,
        requests: int,
        tokens: int,
        window_seconds: float,
        request_limit: int,
        token_limit: int,
    ) -> QuotaDecision:
        bucket = int(time.time() // 10) * 10
        cutoff = time.time() - window_seconds
        sql_add = (
            f'INSERT INTO "{self._schema}".readiness_counters'
            " (scope_key, bucket_start, requests, tokens) VALUES ($1, to_timestamp($2), $3, $4)"
            " ON CONFLICT (scope_key, bucket_start) DO UPDATE SET"
            f' requests = "{self._schema}".readiness_counters.requests + EXCLUDED.requests,'
            f' tokens = "{self._schema}".readiness_counters.tokens + EXCLUDED.tokens'
        )
        sql_sum = (
            f'SELECT COALESCE(SUM(requests), 0), COALESCE(SUM(tokens), 0)'
            f' FROM "{self._schema}".readiness_counters'
            " WHERE scope_key = $1 AND bucket_start >= to_timestamp($2)"
        )
        sql_trim = (
            f'DELETE FROM "{self._schema}".readiness_counters'
            " WHERE bucket_start < to_timestamp($1)"
        )
        async with self._pool.acquire() as conn:  # type: ignore[attr-defined]
            async with conn.transaction():
                await conn.execute(sql_add, key[:256], bucket, requests, tokens)
                row = await conn.fetchrow(sql_sum, key[:256], cutoff)
                await conn.execute(sql_trim, time.time() - 172800)
        used_requests = int(row[0])
        used_tokens = int(row[1])
        if used_requests > request_limit or used_tokens > token_limit:
            raise PortError(
                AgentErrorCode.BUDGET_EXHAUSTED,
                "İstek veya token kotası aşıldı.",
                port="ReadinessGate",
            )
        return QuotaDecision(key=key, requests=used_requests, tokens=used_tokens)
