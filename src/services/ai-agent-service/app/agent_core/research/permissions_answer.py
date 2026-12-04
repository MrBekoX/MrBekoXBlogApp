"""Answer the narrow Claude Code file-editing comparison from the official mode table."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from ..content.anchors import fold_text

_OFFICIAL_URL = "https://code.claude.com/docs/en/permissions"
_CLAUSE = re.compile(r"[.!?](?=\s|$)")
_COMPARE_TR = re.compile(
    r"(?:bu (?:yazidaki|makaledeki) )?claude code(?:'un|'daki|'da)? plan (?:mode|modu) (?:ile|ve) "
    r"accept\s*edits(?: modlarini)? (?:kaynak )?dosya duzenleme izinleri acisindan karsilastir"
)
_COMPARE_EN = re.compile(
    r"(?:compare|contrast) claude code(?:'s)? plan mode (?:and|with|versus) accept\s*edits "
    r"(?:for|in terms of) (?:editing (?:source )?files|file[- ]editing permissions)"
    r"|can claude code(?:'s)? plan mode (?:and|or) accept\s*edits edit (?:source )?files"
)
_FOLLOWUP = re.compile(r"her modda (?:claude )?(?:kaynak )?dosyalarini duzenleyebilir mi"
                       r"|can claude edit (?:source )?files in (?:each|either) mode")
_SOURCE = re.compile(r"(?:yalnizca )?resmi claude code(?: izin)? belgelerine dayan(?:arak acikla)?"
                     r"|(?:use|cite|rely on) (?:the )?official claude code (?:permissions )?(?:docs|documentation)")
_SECTION = re.compile(r"^[# \t]*permission modes[ \t]*$", re.I)
_HEADER = re.compile(r"^\|?\s*mode(?:\s*\|\s*|\s+)description\s*\|?$", re.I)
_SEPARATOR = re.compile(r"[|:\s-]+")
_ROW = re.compile(r"^\|?\s*`?(default|manual|acceptedits|plan|auto|dontask|bypasspermissions)`?"
                  r"(?:\s*\|\s*|\s+).+", re.I)
_PLAN_DENIAL = re.compile(r"\b(?:does not|doesn't|cannot|can not|can't) edit (?:your |the )?source files\b")
_PLAN_ACTION = re.compile(r"\b(?:reads|can read) (?:source )?files\b")
_PLAN_ALLOWANCE = re.compile(r"\b(?:can|may|does|will|is allowed to) (?:edit|modify|write) (?:your |the )?source files\b")
_AUTO_EDIT = re.compile(r"\bautomatically accepts file edits\b")
_EDIT_SCOPE = re.compile(r"\b(?:paths )?in (?:the )?working director(?:y|ies) (?:or|and) "
                         r"(?:configured )?additional\s*directories\b")
_EDIT_DENIAL = re.compile(r"\b(?:does not|doesn't|cannot|can't|never) (?:accept|allow|approve|edit) "
                           r"(?:source files|file edits|files)\b")


@dataclass(frozen=True)
class DocumentedPermissionsAnswer:
    answer: str
    web_quotes: tuple[tuple[str, str], ...]


def _plain(value: str) -> str:
    return " ".join(fold_text(value).replace("’", "'").replace("î", "i").replace("`", "").split())


def _supported_question(question: str) -> bool:
    if len(question) > 1500:
        return False
    clauses = [_plain(clause) for clause in _CLAUSE.split(question) if clause.strip()]
    main = [clause for clause in clauses if _COMPARE_TR.fullmatch(clause) or _COMPARE_EN.fullmatch(clause)]
    return len(main) == 1 and all(clause in main or _FOLLOWUP.fullmatch(clause) or _SOURCE.fullmatch(clause)
                                  for clause in clauses)


def _mode_quotes(text: str) -> tuple[str, str] | None:
    lines = text.splitlines()
    sets: set[tuple[str, str]] = set()
    for index, line in enumerate(lines):
        if not _SECTION.fullmatch(line.strip()):
            continue
        header = next((offset for offset in range(index + 1, min(len(lines), index + 12))
                       if _HEADER.fullmatch(lines[offset].strip())), None)
        if header is None:
            continue
        modes: dict[str, list[str]] = {}
        for raw in lines[header + 1:header + 14]:
            row = raw.strip()
            if not modes and (not row or _SEPARATOR.fullmatch(row)):
                continue
            mode = _ROW.fullmatch(row) if len(row) <= 800 else None
            if not mode:
                break
            modes.setdefault(mode[1].casefold(), []).append(row)
        plans, accepts = modes.get("plan", []), modes.get("acceptedits", [])
        if not plans and not accepts:
            continue
        if len(plans) != 1 or len(accepts) != 1:
            return None
        plan, accept = plans[0], accepts[0]
        p, a = _plain(plan), _plain(accept)
        if not (_PLAN_DENIAL.search(p) and _PLAN_ACTION.search(p) and not _PLAN_ALLOWANCE.search(p)
                and _AUTO_EDIT.search(a) and _EDIT_SCOPE.search(a) and not _EDIT_DENIAL.search(a)):
            return None
        sets.add((plan, accept))
    return next(iter(sets)) if len(sets) == 1 else None


def build_documented_permissions_answer(
    question: str, language: str, official_docs: Mapping[str, str],
) -> DocumentedPermissionsAnswer | None:
    """Produce an answer only when both official rows prove the requested behavior."""
    if not _supported_question(question):
        return None
    text = official_docs.get(_OFFICIAL_URL, "")
    if not text or len(text) > 500_000:
        return None
    quotes = _mode_quotes(text)
    if quotes is None:
        return None
    if language.casefold().startswith("tr"):
        answer = (
            "Plan Mode kaynak dosyalarını düzenlemez. Claude bu modda dosyaları okuyup inceleyebilir.\n\n"
            "Accept Edits kaynak dosyalarını düzenleyebilir. Claude çalışma dizini ve `additionalDirectories` ile "
            "eklenen dizinler içindeki dosya düzenlemelerini otomatik onaylar."
        )
    else:
        answer = (
            "Plan Mode does not edit source files. Claude can read and inspect them in this mode.\n\n"
            "Accept Edits can edit source files. It automatically approves file edits in the working directory "
            "and directories added through `additionalDirectories`."
        )
    return DocumentedPermissionsAnswer(answer, tuple((_OFFICIAL_URL, quote) for quote in quotes))
