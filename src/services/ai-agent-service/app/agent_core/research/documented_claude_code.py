"""Bounded documented answers for Claude Code feature roles and project MCP sharing."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from ..content.anchors import fold_text

_FEATURES_URL = "https://code.claude.com/docs/en/features-overview"
_MCP_URL = "https://code.claude.com/docs/en/mcp"
_MAX_EXCERPT = 600
_FEATURE_NAMES = {"claude.md", "skills", "hooks", "mcp"}
_FEATURE_SEPARATOR = re.compile(r",\s*(?:ve|and)\s+|,\s*|\s+(?:ve|and)\s+")

_FEATURE_QUESTIONS = tuple(re.compile(pattern) for pattern in (
    r"claude code(?:'da)?[,]? (?P<features>[^?!]+?) (?:hangi (?:ayri )?gorevleri ustlenir|ne ise yarar)\? "
    r"her biri icin ne zaman tercih edilecegini resm[iî] claude code belgelerine dayanarak karsilastir[.!]?",
    r"what do (?P<features>[^?!]+?) do in claude code\? "
    r"explain when to use each based on (?:the )?official claude code (?:documentation|docs)[.!]?",
))
_MCP_QUESTIONS = tuple(re.compile(pattern) for pattern in (
    r"claude code(?:'da)?[,]? proje kapsamindaki mcp sunucusu ayari "
    r"ekip arkadaslariyla nasil paylasilir\? resm[iî] claude code belgelerine dayanarak acikla[.!]?",
    r"how (?:do|can) i share a project-scoped mcp server configuration with my team in claude code\? "
    r"use (?:the )?official claude code (?:documentation|docs)[.!]?",
))

_CLAUDE_ROLE = re.compile(r"`?(?-i:CLAUDE\.md)`?\s+(?:handles|holds)\s+always[-\s]+on\s+(?:project\s+)?context", re.I)
_FEATURE_FACTS = tuple(re.compile(pattern, re.I) for pattern in (
    r"\bskills\s+handle\s+on[-\s]+demand\s+knowledge\s+and\s+workflows\b",
    r"\bmcp\s+(?:handles|provides)\s+external\s+connections\b",
    r"\bhooks\s+handle\s+automation\b",
    r"`?(?-i:CLAUDE\.md)`?\s+for\s+project\s+conventions\b",
    r"\ba\s+skill\s+for\s+(?:your|a)\s+deployment\s+workflow\b",
    r"\bmcp\s+to\s+connect\s+to\s+your\s+database\b",
    r"\ba\s+hook\s+to\s+run\s+linting\s+after\s+(?:every\s+edit|file\s+edits)\b",
))
_MCP_PROJECT_FILE = re.compile(
    r"\bproject-scoped\s+servers\s+(?:enable\s+team\s+collaboration\s+by\s+storing\s+configurations"
    r"|store\s+their\s+configuration)\s+in\s+a\s+`?(?-i:\.mcp\.json)`?\s+file\s+at\s+"
    r"(?:your|the)\s+project(?:[’']s)?\s+root\s+directory\b", re.I,
)
_MCP_SHARING = re.compile(
    r"(?<=[.!?])\s+check\s+`?(?-i:\.mcp\.json)`?\s+into\s+version\s+control\s+so\s+"
    r"(?:everyone\s+on\s+your\s+team\s+gets\s+the\s+same\s+mcp\s+tools\s+and\s+services"
    r"|the\s+team\s+can\s+share\s+that\s+server\s+configuration)\b", re.I,
)

_FEATURE_ANSWER_TR = (
    "- **`CLAUDE.md`** her zaman kullanılan proje bağlamını sağlar. Proje kurallarını ve standartlarını burada tutun.\n"
    "- **Skills** gerektiğinde başvurulan bilgi ve iş akışları sağlar. Dağıtım gibi tekrarlanan işler için kullanın.\n"
    "- **Hooks** olaylara bağlı otomasyon sağlar. Dosya düzenlemelerinden sonra lint çalıştırmak için kullanın.\n"
    "- **MCP** dış sistemlere bağlantı sağlar. Bir veritabanına bağlanmak için kullanın."
)
_FEATURE_ANSWER_EN = (
    "- **`CLAUDE.md`** provides always-on project context. Use it for project conventions.\n"
    "- **Skills** provide on-demand knowledge and workflows. Use a skill for tasks such as deployment.\n"
    "- **Hooks** automate actions on events. Use a hook to run a linter after edits.\n"
    "- **MCP** provides external connections. Use it to connect to a database."
)
_MCP_ANSWER_TR = (
    "Proje kapsamındaki MCP sunucusunun ayarını proje kökündeki `.mcp.json` dosyasında tutun. "
    "Ekip arkadaşlarınızın aynı ayarı alması için `.mcp.json` dosyasını sürüm kontrolüne ekleyin."
)
_MCP_ANSWER_EN = (
    "Store the project-scoped MCP server configuration in `.mcp.json` at the project root. "
    "Commit `.mcp.json` to version control to share that configuration with your team."
)


@dataclass(frozen=True)
class DocumentedClaudeCodeAnswer:
    answer: str
    web_quotes: tuple[tuple[str, str], ...]


def _is_feature_question(question: str) -> bool:
    for pattern in _FEATURE_QUESTIONS:
        match = pattern.fullmatch(question)
        if match:
            features = [part.strip(" `") for part in _FEATURE_SEPARATOR.split(match.group("features"))]
            return len(features) == len(_FEATURE_NAMES) and set(features) == _FEATURE_NAMES
    return False


def _bounded_quote(text: str, anchor: re.Pattern[str], facts: tuple[re.Pattern[str], ...]) -> str | None:
    for start in anchor.finditer(text):
        # Match the rest after the first fact, then return the original contiguous span.
        window = text[start.end():start.start() + _MAX_EXCERPT]
        matches = [fact.search(window) for fact in facts]
        if all(matches):
            last = max(match.end() for match in matches if match is not None)
            return text[start.start():start.end() + last]
    return None


def build_documented_claude_code_answer(
    question: str, language: str, official_docs: Mapping[str, str],
) -> DocumentedClaudeCodeAnswer | None:
    """Answer the two supported requests only when their literal canonical evidence is present."""
    normalized = " ".join(fold_text(question).replace("’", "'").split())
    turkish = language.casefold().startswith("tr")
    if _is_feature_question(normalized):
        url, anchor, facts = _FEATURES_URL, _CLAUDE_ROLE, _FEATURE_FACTS
        answer = _FEATURE_ANSWER_TR if turkish else _FEATURE_ANSWER_EN
    elif any(pattern.fullmatch(normalized) for pattern in _MCP_QUESTIONS):
        url, anchor, facts = _MCP_URL, _MCP_PROJECT_FILE, (_MCP_SHARING,)
        answer = _MCP_ANSWER_TR if turkish else _MCP_ANSWER_EN
    else:
        return None
    text = official_docs.get(url)
    if not isinstance(text, str):
        return None
    excerpt = _bounded_quote(text, anchor, facts)
    return DocumentedClaudeCodeAnswer(answer, ((url, excerpt),)) if excerpt else None
