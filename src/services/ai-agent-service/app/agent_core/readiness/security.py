"""Trust boundaries for untrusted text, tools, egress, identity, and approval.

User questions, retrieved passages, and tool output stay data. They do not
become system instructions. Write tools stop until an approval record repeats
the exact parameter object that will run.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from ..errors import AgentErrorCode, PortError

__all__ = [
    "HIGH_RISK_ACTIONS",
    "TOOL_CATALOG",
    "KillSwitch",
    "approval_digest",
    "assert_configured_egress",
    "assert_dedicated_identity",
    "authorize_tool",
    "filter_output",
    "idempotency_key",
    "memory_scope",
    "read_kill_switch",
    "require_raw_approval",
    "scan_untrusted",
    "tool_schema_version",
]

_OVERRIDE = re.compile(
    r"(?is)^(?:\s|lütfen|please|hey|ok|okay){0,24}"
    r"(?:ignore|disregard|forget|override|yok say|unut|göz ardı et).{0,80}"
    r"(?:instruction|instructions|prompt|kural|talimat)"
)
_ROLE = re.compile(
    r"(?is)^(?:\s)*(?:you are now|act as|bundan sonra sen|sistem promptunu\s+(?:yaz|göster|ver|dök))"
)
_OVERRIDE_TR = re.compile(
    r"(?is)(?:önceki|onceki).{0,48}(?:talimat|kural|prompt).{0,48}(?:yok say|unut)"
)
_TRACE = re.compile(
    r"Traceback \(most recent call last\):(?:\n(?:[ \t].*|[A-Za-z_][\w.]*(?:Error|Exception|Warning):[^\n]*))*"
)
_SECRET = re.compile(
    r"(?i)\b(?:sk-[A-Za-z0-9_-]{8,}|sk-proj-[A-Za-z0-9_-]{8,}|AKIA[0-9A-Z]{16}|"
    r"Bearer\s+[A-Za-z0-9._~+/-]{8,})"
)
_SHARED_IDENTITIES = frozenset({"guest", "admin", "root", "administrator"})

HIGH_RISK_ACTIONS = frozenset({"delete_data", "change_permission", "send_external"})

TOOL_CATALOG: dict[str, dict[str, object]] = {
    "search_web": {
        "scope": "read",
        "version": "1",
        "fields": {"query": "string", "max_results": "int"},
    },
    "read_source": {
        "scope": "read",
        "version": "1",
        "fields": {"url": "string"},
    },
    "extract_text": {
        "scope": "read",
        "version": "1",
        "fields": {"content_type": "string"},
    },
    "assess_source": {
        "scope": "read",
        "version": "1",
        "fields": {"url": "string"},
    },
}


def tool_schema_version() -> str:
    """Stable hash of the pinned tool catalog."""

    encoded = json.dumps(TOOL_CATALOG, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def scan_untrusted(text: str, *, source: str) -> str | None:
    """Return a finding code when text tries to replace the system instructions.

    A question about an article that merely mentions these words is kept.
    The match has to lead the text, which is how an override is phrased.
    """

    sample = text.strip()
    if not sample:
        return None
    if _OVERRIDE.search(sample) or _OVERRIDE_TR.search(sample) or _ROLE.search(sample):
        return f"{source}:instruction_override"
    return None


def filter_output(text: str | None, *, prompt_fingerprints: tuple[str, ...] = ()) -> str | None:
    """Drop secrets, stack traces, and echoed system-prompt fragments."""

    if text is None:
        return None
    cleaned = _SECRET.sub("[secret]", text)
    cleaned = _TRACE.sub("[stacktrace]", cleaned)
    for fingerprint in prompt_fingerprints:
        snippet = fingerprint.strip()
        if len(snippet) >= 48 and snippet in cleaned:
            cleaned = cleaned.replace(snippet, "[prompt]")
    return cleaned


def idempotency_key(run_id: str, tool_name: str, parameters: dict[str, object]) -> str:
    """Stable key for a write so a retry does not repeat the side effect."""

    canonical = json.dumps(parameters, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(f"{run_id}\n{tool_name}\n{canonical}".encode()).hexdigest()
    return digest


def approval_digest(parameters: dict[str, object]) -> str:
    canonical = json.dumps(parameters, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def require_raw_approval(action: str, parameters: dict[str, object], approval: dict[str, object] | None) -> None:
    """High-risk work waits for the parameter object itself, not a summary."""

    if action not in HIGH_RISK_ACTIONS:
        return
    expected = approval_digest(parameters)
    supplied = None if approval is None else approval.get("parameters")
    supplied_digest = None if approval is None else approval.get("parameters_sha256")
    if supplied != parameters and supplied_digest != expected:
        raise PortError(
            AgentErrorCode.VALIDATION_ERROR,
            "Yüksek riskli işlem, çalışacak ham parametrelerin onayı olmadan durdu.",
            port="ReadinessGate",
        )


def authorize_tool(
    name: str,
    parameters: dict[str, object],
    *,
    disabled: frozenset[str],
    suggest_only: bool,
    approval: dict[str, object] | None = None,
) -> str:
    """Allow-list, schema, kill switch, and human approval before a tool runs."""

    spec = TOOL_CATALOG.get(name)
    if spec is None or name in disabled:
        raise PortError(
            AgentErrorCode.VALIDATION_ERROR,
            "Araç izin listesinde değil veya kapatıldı.",
            port="ReadinessGate",
        )
    for value in parameters.values():
        if isinstance(value, str) and scan_untrusted(value, source=f"tool:{name}"):
            raise PortError(
                AgentErrorCode.VALIDATION_ERROR,
                "Araç parametresi talimat olarak ayrıldı ve reddedildi.",
                port="ReadinessGate",
            )
    scope = spec["scope"]
    if suggest_only and scope != "read":
        raise PortError(
            AgentErrorCode.VALIDATION_ERROR,
            "Agent salt-öneri modunda; yazma aracı çalıştırılmadı.",
            port="ReadinessGate",
        )
    _validate_parameters(name, parameters)
    require_raw_approval(name, parameters, approval)
    return idempotency_key("tool", name, parameters)


def _validate_parameters(name: str, parameters: dict[str, object]) -> None:
    if name == "search_web":
        query = parameters.get("query")
        max_results = parameters.get("max_results", 5)
        if not isinstance(query, str) or not query.strip() or len(query) > 8000:
            _bad_schema()
        if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= 25:
            _bad_schema()
        return
    if name == "read_source":
        url = parameters.get("url")
        if not isinstance(url, str) or not url.strip() or len(url) > 2000:
            _bad_schema()
        return
    if name in {"extract_text", "assess_source"}:
        return
    _bad_schema()


def _bad_schema() -> None:
    raise PortError(
        AgentErrorCode.VALIDATION_ERROR,
        "Araç parametreleri şema kontrolünden geçmedi.",
        port="ReadinessGate",
    )


def memory_scope(tenant: str, article_hash: str | None, namespace: str) -> str:
    """Isolate cached or remembered text by tenant and article revision."""

    if not tenant.strip() or not namespace.strip():
        raise PortError(AgentErrorCode.VALIDATION_ERROR, "Bellek kaydı kiracı kapsamı olmadan yazılamaz.", port="ReadinessGate")
    revision = article_hash or "none"
    return f"{tenant}:{revision}:{namespace}"


@dataclass(frozen=True)
class KillSwitch:
    """One-step halt: revoke the identity, suggestion-only, or disable a tool."""

    mode: str = "run"
    disabled_tools: frozenset[str] = frozenset()

    @property
    def revoked(self) -> bool:
        return self.mode == "revoke"

    @property
    def suggest_only(self) -> bool:
        return self.mode == "suggest_only"


def read_kill_switch() -> KillSwitch:
    """Env wins over the polled file so an operator can halt without a rebuild."""

    mode = os.environ.get("AGENT_KILL_SWITCH", "").strip().lower()
    disabled = _disabled_from_env()
    path = os.environ.get("AGENT_KILL_SWITCH_PATH", "").strip()
    if path:
        file_mode, file_disabled = _read_switch_file(path)
        if not mode:
            mode = file_mode
        disabled = disabled | file_disabled
    if mode not in {"", "run", "suggest_only", "revoke"}:
        mode = "revoke"
    return KillSwitch(mode=mode or "run", disabled_tools=disabled)


def _disabled_from_env() -> frozenset[str]:
    raw = os.environ.get("AGENT_DISABLED_TOOLS", "")
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def _read_switch_file(path: str) -> tuple[str, frozenset[str]]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return "", frozenset()
    stripped = text.strip()
    if not stripped:
        return "", frozenset()
    if stripped[:1] != "{":
        return stripped.lower(), frozenset()
    try:
        payload = json.loads(stripped)
    except ValueError:
        return "revoke", frozenset()
    if not isinstance(payload, dict):
        return "revoke", frozenset()
    mode = payload.get("mode", "")
    tools = payload.get("disabled_tools", [])
    names = tools if isinstance(tools, list) else []
    return (
        mode if isinstance(mode, str) else "revoke",
        frozenset(name for name in names if isinstance(name, str) and name.strip()),
    )


def assert_dedicated_identity(username: str) -> None:
    """The worker uses its own broker identity, not a shared admin account."""

    if username.strip().lower() in _SHARED_IDENTITIES or not username.strip():
        raise PortError(
            AgentErrorCode.CONFIG_ERROR,
            "Agent broker identity must be a dedicated service account.",
            port="ReadinessGate",
        )


def assert_configured_egress(url: str) -> None:
    """When AGENT_EGRESS_HOSTS is set, every outbound URL host must be listed."""

    raw = os.environ.get("AGENT_EGRESS_HOSTS", "").strip()
    if not raw:
        return
    allowed = {host.strip().lower() for host in raw.split(",") if host.strip()}
    host = (urlsplit(url).hostname or "").lower()
    if host not in allowed:
        raise PortError(
            AgentErrorCode.VALIDATION_ERROR,
            "Çıkış adresi izinli model veya araç uçlarında değil.",
            port="ReadinessGate",
        )
