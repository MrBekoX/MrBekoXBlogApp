"""Production readiness gate used by the worker before and after a run."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from ..errors import AgentErrorCode, PortError
from ..models.outcome import AgentOutcome
from ..telemetry import trace_operation
from .cache import QueryCache
from .catalog import prompt_fingerprints, prompt_version
from .observe import AuditLog, Metrics, PostgresAuditWriter, bind_metrics
from .quota import MemoryQuota, PostgresQuota
from .security import (
    KillSwitch,
    assert_dedicated_identity,
    authorize_tool,
    filter_output,
    memory_scope,
    read_kill_switch,
    scan_untrusted,
)

__all__ = [
    "ReadinessGate",
    "assert_dedicated_identity",
    "build_readiness",
    "default_gate",
]

_DEFAULT_REQUESTS = 100_000
_DEFAULT_TOKENS = 100_000_000


def _env_int(name: str, default: int, env: Mapping[str, str] | None = None) -> int:
    source = os.environ if env is None else env
    raw = source.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _env_float(name: str, default: float, env: Mapping[str, str] | None = None) -> float:
    source = os.environ if env is None else env
    raw = source.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass
class ReadinessGate:
    """Admit a run, screen tools, and record a masked trajectory."""

    quota: object | None = None
    audit: AuditLog | None = None
    metrics: Metrics | None = None
    cache: QueryCache | None = None
    audit_writer: object | None = None
    window_seconds: float = 60.0
    user_requests: int = _DEFAULT_REQUESTS
    user_tokens: int = _DEFAULT_TOKENS
    global_requests: int = _DEFAULT_REQUESTS
    global_tokens: int = _DEFAULT_TOKENS
    ip_requests: int = _DEFAULT_REQUESTS
    ip_tokens: int = _DEFAULT_TOKENS
    daily_tokens: int = _DEFAULT_TOKENS
    token_spike: int = 1_000_000
    tool_spike: int = 100_000
    cache_mode: str = ""

    def __post_init__(self) -> None:
        if self.quota is None:
            self.quota = MemoryQuota()
        if self.audit is None:
            self.audit = AuditLog()
        if self.metrics is None:
            self.metrics = Metrics()
        if self.cache is None:
            self.cache = QueryCache()
        bind_metrics(self.metrics)
        self._prompt_version = prompt_version()
        self._fingerprints = prompt_fingerprints()
        self._tool_counts: dict[str, int] = {}

    async def admit_run(
        self,
        *,
        user_ref: str,
        conversation_id: str,
        question: str,
        article_hash: str | None = None,
        client_ip: str | None = None,
    ) -> KillSwitch:
        switch = read_kill_switch()
        with trace_operation(
            "invoke_agent",
            attributes={"blogapp.prompt.version": self._prompt_version, "blogapp.run.intent": "article"},
        ):
            if switch.revoked:
                self.metrics.reject("kill_switch_revoke")
                raise PortError(
                    AgentErrorCode.VALIDATION_ERROR,
                    "Agent kimliği durduruldu; yeni yürütme başlamaz.",
                    port="ReadinessGate",
                )
            finding = scan_untrusted(question, source="user")
            await self._persist({
                "kind": "user_input",
                "tenant": user_ref,
                "conversation": conversation_id,
                "article_hash": article_hash,
                "finding": finding,
                "text": question[:2000],
            })
            if finding is not None:
                self.metrics.reject(finding)
                raise PortError(
                    AgentErrorCode.VALIDATION_ERROR,
                    "Girdi talimat olarak değil güvenilmez veri olarak ayrıldı ve reddedildi.",
                    port="ReadinessGate",
                )
            await self._charge(user_ref, conversation_id, client_ip, requests=1, tokens=0)
        return switch

    async def _persist(self, body: dict[str, object]) -> None:
        record = self.audit.append(body)
        writer = self.audit_writer
        if writer is not None:
            await writer.write(record)  # type: ignore[attr-defined]

    async def _charge(
        self,
        user_ref: str,
        conversation_id: str,
        client_ip: str | None,
        *,
        requests: int,
        tokens: int,
    ) -> None:
        scopes = [
            (f"user:{user_ref or conversation_id}", self.user_requests, self.user_tokens),
            ("global", self.global_requests, self.global_tokens),
        ]
        if client_ip:
            scopes.append((f"ip:{client_ip}", self.ip_requests, self.ip_tokens))
        for key, request_limit, token_limit in scopes:
            await self.quota.consume(  # type: ignore[attr-defined]
                key,
                requests=requests,
                tokens=tokens,
                window_seconds=self.window_seconds,
                request_limit=request_limit,
                token_limit=token_limit,
            )
        if tokens:
            await self.quota.consume(  # type: ignore[attr-defined]
                "daily",
                requests=0,
                tokens=tokens,
                window_seconds=86_400,
                request_limit=10**12,
                token_limit=self.daily_tokens,
            )
            if tokens >= self.token_spike:
                self.metrics.alert("token_spike")

    async def authorize(self, name: str, parameters: dict[str, object], *, switch: KillSwitch | None = None,
                  approval: dict[str, object] | None = None, run_id: str = "") -> str:
        active = switch or read_kill_switch()
        with trace_operation("execute_tool", attributes={"blogapp.tool.name": name}):
            try:
                key = authorize_tool(
                    name,
                    parameters,
                    disabled=active.disabled_tools,
                    suggest_only=active.suggest_only,
                    approval=approval,
                )
            except PortError:
                self.metrics.observe_tool(ok=False)
                self.metrics.reject(f"tool:{name}")
                raise
        count = self._tool_counts.get(run_id or name, 0) + 1
        self._tool_counts[run_id or name] = count
        if count > self.tool_spike:
            self.metrics.observe_tool(ok=False)
            self.metrics.alert("tool_frequency")
            raise PortError(
                AgentErrorCode.BUDGET_EXHAUSTED,
                "Araç çağrı sıklığı sınırını aştı.",
                port="ReadinessGate",
            )
        await self._persist({"kind": "tool", "name": name, "parameters": parameters, "idempotency_key": key})
        self.metrics.observe_tool(ok=True)
        return key

    async def note_tool_output(self, name: str, output: str) -> str | None:
        finding = scan_untrusted(output, source=f"tool:{name}")
        await self._persist({"kind": "tool_output", "name": name, "finding": finding, "text": output[:2000]})
        return finding

    def filter_text(self, text: str | None) -> str | None:
        return filter_output(text, prompt_fingerprints=self._fingerprints)

    async def finish(
        self,
        *,
        user_ref: str,
        conversation_id: str,
        question: str,
        article_hash: str | None,
        outcome: AgentOutcome,
        latency_seconds: float,
        loop_cut: bool,
    ) -> AgentOutcome:
        answer = self.filter_text(outcome.answer)
        report = self.filter_text(outcome.report)
        if answer != outcome.answer or report != outcome.report:
            outcome = outcome.model_copy(update={"answer": answer, "report": report})
        tokens = outcome.usage.total_tokens
        try:
            await self._charge(user_ref, conversation_id, None, requests=0, tokens=tokens)
        except PortError as error:
            if error.code is not AgentErrorCode.BUDGET_EXHAUSTED:
                raise
            self.metrics.alert("daily_token_limit")
        self.metrics.observe_run(
            latency_seconds=latency_seconds,
            input_tokens=outcome.usage.prompt_tokens,
            output_tokens=outcome.usage.completion_tokens,
            loop_cut=loop_cut,
        )
        await self._persist({
            "kind": "outcome",
            "status": outcome.status.value,
            "answer": answer,
            "report": report,
            "tokens": tokens,
        })
        if self.cache_mode == "exact" and outcome.answer:
            scope = memory_scope(user_ref or conversation_id, article_hash, self._prompt_version)
            self.cache.store(scope=scope, question=question, payload=outcome.model_dump(mode="json"))
        return outcome

    def cached_outcome(
        self,
        *,
        user_ref: str,
        conversation_id: str,
        question: str,
        article_hash: str | None,
        vector: tuple[float, ...] | None = None,
    ) -> AgentOutcome | None:
        if self.cache_mode != "exact":
            return None
        scope = memory_scope(user_ref or conversation_id, article_hash, self._prompt_version)
        payload = self.cache.lookup(scope=scope, question=question, vector=vector)
        if payload is None:
            return None
        return AgentOutcome.model_validate(payload)


_default: ReadinessGate | None = None


def default_gate() -> ReadinessGate:
    global _default
    if _default is None:
        _default = ReadinessGate(
            audit=AuditLog(ttl_seconds=_env_float("AGENT_AUDIT_TTL_SECONDS", 2_592_000.0)),
            window_seconds=_env_float("AGENT_RATE_WINDOW_SECONDS", 60.0),
            user_requests=_env_int("AGENT_RATE_USER_REQUESTS", _DEFAULT_REQUESTS),
            user_tokens=_env_int("AGENT_RATE_USER_TOKENS", _DEFAULT_TOKENS),
            global_requests=_env_int("AGENT_RATE_GLOBAL_REQUESTS", _DEFAULT_REQUESTS),
            global_tokens=_env_int("AGENT_RATE_GLOBAL_TOKENS", _DEFAULT_TOKENS),
            ip_requests=_env_int("AGENT_RATE_IP_REQUESTS", _DEFAULT_REQUESTS),
            ip_tokens=_env_int("AGENT_RATE_IP_TOKENS", _DEFAULT_TOKENS),
            daily_tokens=_env_int("AGENT_DAILY_TOKEN_LIMIT", _DEFAULT_TOKENS),
            token_spike=_env_int("AGENT_TOKEN_SPIKE", 1_000_000),
            tool_spike=_env_int("AGENT_TOOL_SPIKE", 100_000),
            cache_mode=os.environ.get("AGENT_QUERY_CACHE", "").strip(),
        )
        _default.metrics.usd_input_per_million = _env_float("AGENT_USD_PER_MILLION_INPUT_TOKENS", 0.0)
        _default.metrics.usd_output_per_million = _env_float("AGENT_USD_PER_MILLION_OUTPUT_TOKENS", 0.0)
    return _default


def build_readiness(pool: object, schema: str, env: Mapping[str, str]) -> ReadinessGate:
    """Compose the gate the production worker uses, including the shared quota."""

    store = env.get("AGENT_READINESS_STORE", "").strip()
    if store == "postgres":
        quota: object = PostgresQuota(pool, schema)
        writer: object | None = PostgresAuditWriter(pool, schema)
    else:
        quota = MemoryQuota()
        writer = None
    gate = ReadinessGate(
        quota=quota,
        audit=AuditLog(ttl_seconds=_env_float("AGENT_AUDIT_TTL_SECONDS", 2_592_000.0, env)),
        audit_writer=writer,
        window_seconds=_env_float("AGENT_RATE_WINDOW_SECONDS", 60.0, env),
        user_requests=_env_int("AGENT_RATE_USER_REQUESTS", _DEFAULT_REQUESTS, env),
        user_tokens=_env_int("AGENT_RATE_USER_TOKENS", _DEFAULT_TOKENS, env),
        global_requests=_env_int("AGENT_RATE_GLOBAL_REQUESTS", _DEFAULT_REQUESTS, env),
        global_tokens=_env_int("AGENT_RATE_GLOBAL_TOKENS", _DEFAULT_TOKENS, env),
        ip_requests=_env_int("AGENT_RATE_IP_REQUESTS", _DEFAULT_REQUESTS, env),
        ip_tokens=_env_int("AGENT_RATE_IP_TOKENS", _DEFAULT_TOKENS, env),
        daily_tokens=_env_int("AGENT_DAILY_TOKEN_LIMIT", _DEFAULT_TOKENS, env),
        token_spike=_env_int("AGENT_TOKEN_SPIKE", 1_000_000, env),
        tool_spike=_env_int("AGENT_TOOL_SPIKE", 100_000, env),
        cache_mode=env.get("AGENT_QUERY_CACHE", "").strip(),
    )
    gate.metrics.usd_input_per_million = _env_float("AGENT_USD_PER_MILLION_INPUT_TOKENS", 0.0, env)
    gate.metrics.usd_output_per_million = _env_float("AGENT_USD_PER_MILLION_OUTPUT_TOKENS", 0.0, env)
    global _default
    _default = gate
    return gate
