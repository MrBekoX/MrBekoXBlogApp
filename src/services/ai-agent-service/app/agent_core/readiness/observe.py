"""Append-only audit, run metrics, anomaly flags, and a small HTML snapshot.

Audit bodies are masked before they are stored. After the TTL, export shows
only a tombstone; the hash chain stays so a later reader can see that a
record existed without reading the original text.
"""

from __future__ import annotations

import hashlib
import html
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .pii import mask_pii

__all__ = ["AuditLog", "AuditRecord", "Metrics", "PostgresAuditWriter", "note_first_token", "render_dashboard"]

_metrics: "Metrics | None" = None


def note_first_token(seconds: float) -> None:
    """Record TTFT. Telemetry must not change the model call."""

    metrics = _metrics
    if metrics is None:
        return
    try:
        metrics.observe_ttft(seconds)
    except Exception:
        return


@dataclass
class AuditRecord:
    sequence: int
    recorded_at: float
    expires_at: float
    prev_hash: str
    record_hash: str
    body: dict[str, object]
    expired: bool = False


class AuditLog:
    """Hash-chained log. Bodies are masked and drop out of export after TTL."""

    def __init__(self, *, ttl_seconds: float = 2_592_000.0, clock: Callable[[], float] | None = None) -> None:
        self._ttl = ttl_seconds
        self._clock = clock or time.time
        self._records: list[AuditRecord] = []

    def append(self, body: dict[str, object]) -> AuditRecord:
        masked = json.loads(mask_pii(json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)))
        previous = self._records[-1].record_hash if self._records else "0" * 64
        encoded = json.dumps(masked, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(previous.encode() + b"\n" + encoded).hexdigest()
        now = self._clock()
        record = AuditRecord(
            sequence=len(self._records) + 1,
            recorded_at=now,
            expires_at=now + self._ttl,
            prev_hash=previous,
            record_hash=digest,
            body=masked,
        )
        self._records.append(record)
        return record

    def sweep(self, *, now: float | None = None) -> int:
        moment = self._clock() if now is None else now
        expired = 0
        for record in self._records:
            if not record.expired and record.expires_at <= moment:
                record.expired = True
                record.body = {"expired": True}
                expired += 1
        return expired

    def verify(self) -> bool:
        previous = "0" * 64
        for record in self._records:
            if record.prev_hash != previous:
                return False
            if not record.expired:
                encoded = json.dumps(record.body, sort_keys=True, separators=(",", ":")).encode()
                digest = hashlib.sha256(previous.encode() + b"\n" + encoded).hexdigest()
                if digest != record.record_hash:
                    return False
            previous = record.record_hash
        return True

    def export(self) -> list[dict[str, object]]:
        self.sweep()
        return [
            {
                "sequence": record.sequence,
                "record_hash": record.record_hash,
                "body": {"expired": True} if record.expired else record.body,
            }
            for record in self._records
        ]


@dataclass
class Metrics:
    """In-process counters for the readiness dashboard."""

    ttft: list[float] = field(default_factory=list)
    latency: list[float] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    tool_success: int = 0
    tool_failure: int = 0
    loop_cuts: int = 0
    guardrail_rejections: int = 0
    alerts: list[str] = field(default_factory=list)
    usd_input_per_million: float = 0.0
    usd_output_per_million: float = 0.0

    def observe_ttft(self, seconds: float) -> None:
        if seconds >= 0:
            self.ttft.append(seconds)

    def observe_run(
        self,
        *,
        latency_seconds: float,
        input_tokens: int,
        output_tokens: int,
        loop_cut: bool,
    ) -> None:
        if latency_seconds >= 0:
            self.latency.append(latency_seconds)
        self.input_tokens += max(input_tokens, 0)
        self.output_tokens += max(output_tokens, 0)
        if loop_cut:
            self.loop_cuts += 1

    def observe_tool(self, *, ok: bool) -> None:
        if ok:
            self.tool_success += 1
        else:
            self.tool_failure += 1

    def reject(self, reason: str) -> None:
        self.guardrail_rejections += 1
        self.alert(reason)

    def alert(self, reason: str) -> None:
        if reason not in self.alerts:
            self.alerts.append(reason)

    @property
    def estimated_usd(self) -> float:
        return (
            self.input_tokens * self.usd_input_per_million
            + self.output_tokens * self.usd_output_per_million
        ) / 1_000_000

    def percentile(self, values: list[float], rank: float) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * rank))))
        return ordered[index]

    def snapshot(self) -> dict[str, object]:
        tools = self.tool_success + self.tool_failure
        return {
            "ttft_seconds": self.percentile(self.ttft, 0.5),
            "latency_p95_seconds": self.percentile(self.latency, 0.95),
            "latency_p99_seconds": self.percentile(self.latency, 0.99),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "estimated_usd": round(self.estimated_usd, 6),
            "tool_success_rate": None if tools == 0 else self.tool_success / tools,
            "loop_cuts": self.loop_cuts,
            "guardrail_rejections": self.guardrail_rejections,
            "alerts": list(self.alerts),
        }


class PostgresAuditWriter:
    """Append masked audit rows. The table has no update path."""

    def __init__(self, pool: object, schema: str) -> None:
        self._pool = pool
        self._schema = schema

    async def write(self, record: AuditRecord) -> None:
        sql = (
            f'INSERT INTO "{self._schema}".readiness_audit'
            " (recorded_at, expires_at, prev_hash, record_hash, body)"
            " VALUES (to_timestamp($1), to_timestamp($2), $3, $4, $5::jsonb)"
        )
        async with self._pool.acquire() as conn:  # type: ignore[attr-defined]
            await conn.execute(
                sql,
                record.recorded_at,
                record.expires_at,
                record.prev_hash,
                record.record_hash,
                json.dumps(record.body, ensure_ascii=False),
            )


def bind_metrics(metrics: Metrics) -> None:
    global _metrics
    _metrics = metrics


def render_dashboard(metrics: Metrics) -> str:
    """Self-contained HTML snapshot. Numbers come from this process only."""

    snapshot = metrics.snapshot()
    rows = []
    for key, value in snapshot.items():
        if key == "alerts":
            continue
        rows.append(
            "<tr><th>"
            + html.escape(key)
            + "</th><td>"
            + html.escape("" if value is None else str(value))
            + "</td></tr>"
        )
    alerts = snapshot["alerts"]
    alert_html = "".join("<li>" + html.escape(str(item)) + "</li>" for item in alerts) or "<li>yok</li>"
    return (
        "<!DOCTYPE html><html lang=\"tr\"><head><meta charset=\"utf-8\">"
        "<title>Agent hazırlık</title></head><body>"
        "<h1>Agent SLA ve maliyet</h1><table>"
        + "".join(rows)
        + "</table><h2>Alarmlar</h2><ul>"
        + alert_html
        + "</ul></body></html>"
    )
