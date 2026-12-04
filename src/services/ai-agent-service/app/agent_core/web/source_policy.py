"""First-party namespaces and public document entry points for explicit source requests."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from ..content.anchors import fold_text

_CLAUDE_HOST = "code.claude.com"
_MICROSOFT_HOST = "learn.microsoft.com"
_CLAUDE_DOCS = f"https://{_CLAUDE_HOST}/docs/en"
_DOTNET_DOCS = f"https://{_MICROSOFT_HOST}/en-us/dotnet/architecture"
_MS_ARCHITECTURE = f"{_DOTNET_DOCS}/modern-web-apps-azure/common-web-application-architectures"
_MS_EF_PERSISTENCE = (
    f"{_DOTNET_DOCS}/microservices/microservice-ddd-cqrs-patterns/"
    "infrastructure-persistence-layer-implementation-entity-framework-core"
)
_DOC_WORD = re.compile(r"\b(?:docs?|documentation|guides?|references?|belge\w*|rehber\w*|dokuman\w*)\b")
_OFFICIAL_WORD = re.compile(r"\b(?:official|first[- ]party|resm[iî])\b")
_CLAUDE_CODE = re.compile(r"\bclaude[ -]+code\b")
_ANTHROPIC_POSSESSIVE = re.compile(r"\banthropic(?:'s|'in|'nin|in|nin)\b")
_MICROSOFT = re.compile(r"\bmicrosoft\b")
_MICROSOFT_POSSESSIVE = re.compile(r"\bmicrosoft(?:'s|'un|'in|'nun|un|in)\b")
_INDEPENDENT = re.compile(r"\b(?:independent\w*|bagimsiz\w*|peer[- ]reviewed|hakemli)\b")
_STUDY = re.compile(r"\b(?:stud(?:y|ies)|calisma\w*|research|arastirma\w*|controlled|kontrollu)\b")
_MCP = re.compile(r"\bmcp\b")
_CLAUDE_FEATURES = (_MCP, *(re.compile(pattern) for pattern in (
    r"\bclaude\.md\b", r"\bskills?\b", r"\bhooks?\b", r"\bsubagents?\b", r"\bplugins?\b",
)))
_PERMISSIONS = re.compile(r"\b(?:plan mode|accept edits|acceptedits|permission\w*|izin\w*)\b")
_MS_LAYERED_TOPIC = re.compile(r"\b(?:onion architecture|clean architecture|layered architecture|onion mimari\w*)\b")
_MS_EF_TOPIC = re.compile(r"\b(?:entity framework core|ef core|repository|repositories)\b")


@dataclass(frozen=True)
class DocumentationScope:
    """Exact hosts and optional documentation path prefixes, without fetch privileges."""

    origins: tuple[tuple[str, str], ...]

    @property
    def allowed_domains(self) -> tuple[str, ...]:
        return tuple(host for host, _ in self.origins)

    def admits_url(self, url: str) -> bool:
        """Validate authority at discovery and after the independent reader's final URL."""
        try:
            parts = urlsplit(url)
            if (parts.scheme != "https" or parts.username is not None or parts.password is not None
                    or parts.port not in (None, 443)):
                return False
            path = posixpath.normpath(unquote(parts.path))
        except ValueError:
            return False
        return any(parts.hostname == host and path.startswith(prefix) for host, prefix in self.origins)


def official_docs_for_query(question: str) -> DocumentationScope | None:
    """Restrict explicitly requested known vendor docs, leaving independent evidence open."""
    folded = fold_text(question).replace("’", "'")
    has_docs = bool(_DOC_WORD.search(folded))
    official = bool(_OFFICIAL_WORD.search(folded))
    if _INDEPENDENT.search(folded) and _STUDY.search(folded):
        return None

    origins = []
    if has_docs and _CLAUDE_CODE.search(folded) and (official or _ANTHROPIC_POSSESSIVE.search(folded)):
        origins.append((_CLAUDE_HOST, "/docs/"))
    if _MICROSOFT.search(folded) and ("microsoft learn" in folded
            or (has_docs and (official or _MICROSOFT_POSSESSIVE.search(folded)))):
        origins.append((_MICROSOFT_HOST, "/"))
    return DocumentationScope(tuple(origins)) if origins else None


def official_documentation_urls(question: str) -> tuple[str, ...]:
    """Locate up to two independently readable documents without storing any answers."""
    scope = official_docs_for_query(question)
    if scope is None:
        return ()
    folded = fold_text(question).replace("’", "'")
    urls = []
    if _CLAUDE_HOST in scope.allowed_domains:
        features = [pattern for pattern in _CLAUDE_FEATURES if pattern.search(folded)]
        if len(features) >= 2:
            urls.append(f"{_CLAUDE_DOCS}/features-overview")
        if _PERMISSIONS.search(folded):
            urls.append(f"{_CLAUDE_DOCS}/permissions")
        if len(features) < 2 and _MCP.search(folded):
            urls.append(f"{_CLAUDE_DOCS}/mcp")
    if _MICROSOFT_HOST in scope.allowed_domains:
        if _MS_LAYERED_TOPIC.search(folded):
            urls.append(_MS_ARCHITECTURE)
        if _MS_EF_TOPIC.search(folded):
            urls.append(_MS_EF_PERSISTENCE)
    return tuple(urls[:2])
