"""Circuit breaker, jittered backoff, and a secondary model when the primary is open.

The breaker lives on one provider instance. A few retryable failures still
reach the provider; a burst opens the circuit and the failover wrapper sends
the same request to the secondary model.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable

from ..errors import AgentErrorCode, PortError
from ..ports import CancellationToken, ModelRequest, ModelResponse

__all__ = ["CircuitBreaker", "FailoverModelProvider", "backoff_seconds"]


def backoff_seconds(attempt: int, *, rng: Callable[[], float] | None = None, cap: float = 8.0) -> float:
    """Full-jitter exponential delay. Attempt 1 is the first retry."""

    draw = rng or random.random
    ceiling = min(cap, 0.25 * (2 ** max(attempt, 1)))
    return ceiling * draw()


class CircuitBreaker:
    """Closed, open, then one trial after the cooldown."""

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        cooldown_seconds: float = 30.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._threshold = failure_threshold
        self._cooldown = cooldown_seconds
        self._clock = clock or time.monotonic
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def open(self) -> bool:
        if self._opened_at is None:
            return False
        if self._clock() - self._opened_at >= self._cooldown:
            return False
        return True

    def raise_if_open(self) -> None:
        if self.open:
            raise PortError(
                AgentErrorCode.PROVIDER_ERROR,
                "Model sağlayıcısının devre kesicisi açık; çağrı gönderilmedi.",
                port="CircuitBreaker",
                retryable=False,
            )

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._threshold:
            self._opened_at = self._clock()


class FailoverModelProvider:
    """Try the primary model, then the secondary after a jittered pause."""

    def __init__(
        self,
        primary: object,
        secondary: object,
        *,
        breaker: CircuitBreaker | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        rng: Callable[[], float] | None = None,
    ) -> None:
        self._primary = primary
        self._secondary = secondary
        self._breaker = breaker or CircuitBreaker()
        self._sleep = sleep or asyncio.sleep
        self._rng = rng or random.random

    async def aclose(self) -> None:
        for provider in (self._primary, self._secondary):
            close = getattr(provider, "aclose", None)
            if close is not None:
                await close()

    async def complete(
        self, request: ModelRequest, *, cancel: CancellationToken | None = None
    ) -> ModelResponse:
        async def _noop(_chunk: str) -> None:
            return None

        return await self.stream_complete(request, cancel=cancel, on_delta=_noop)

    async def stream_complete(
        self,
        request: ModelRequest,
        *,
        cancel: CancellationToken | None = None,
        on_delta: Callable[[str], Awaitable[None]],
    ) -> ModelResponse:
        if not self._breaker.open:
            try:
                response = await self._primary.stream_complete(request, cancel=cancel, on_delta=on_delta)
            except PortError as error:
                if error.code not in {AgentErrorCode.PROVIDER_ERROR, AgentErrorCode.TIMEOUT}:
                    raise
                self._breaker.record_failure()
            else:
                self._breaker.record_success()
                return response
        await self._sleep(backoff_seconds(1, rng=self._rng))
        if cancel is not None:
            cancel.raise_if_cancelled()
        return await self._secondary.stream_complete(request, cancel=cancel, on_delta=on_delta)
