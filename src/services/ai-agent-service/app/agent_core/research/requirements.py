"""Question obligations that are checked against retained, grounded answer text."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..content.anchors import fold_text
from ..grounding import GroundedClaim


@dataclass(frozen=True)
class ResearchRequirement:
    text: str
    role: str = "source"
    markers: tuple[str, ...] = ()
    contradictions: tuple[str, ...] = ()


_MCP_FILE = r"(?<![\w.])\.mcp\.json(?![\w.])"
_PROJECT_ROOT = r"\b(?:root|kok\w*)\b"
_VERSION_CONTROL = r"\b(?:git|commit\w*|version control|surum kontrol\w*|depoya ekle\w*)\b"
_MCP_SHARING = re.compile(r"\b(?:paylas\w*|share\w*|sharing|team|ekip\w*)\b")
_PROJECT_SCOPE = re.compile(r"\b(?:project[- ]scop\w*|proje kapsam\w*)\b")
_LOCAL_ONLY = re.compile(r"\b(?:local[- ]only|only local\w*|without sharing|do not share|don't share|"
                         r"paylasmadan|paylasmamak|paylasmak istemiyorum|sadece yerel\w*|yalnizca yerel\w*)\b")
_PLAN_MODE = r"\bplan(?:lama)? (?:mode|mod\w*)\b"
_ACCEPT_EDITS = r"\baccept\s*edit\w*\b"
_NO_EDIT = (r"\b(?:does not edit|doesn't edit|without editing|read[- ]only|cannot edit|can't edit|"
            r"duzenleme(?:z|den| yapmaz)|duzenleyemez|degistirme(?:z|den)|degistiremez|dokunma(?:z|dan)|salt okunur)\b")
_PLAN_EDITS = (_PLAN_MODE + r"(?:(?!\b(?:but|whereas|while|ancak|ama|ise|oysa|accept)\b)[^.!?;\n]){0,90}"
               r"\b(?:can edit|can modify|allows edits|duzenleyebilir|degistirebilir|duzenlemesine izin verir)\b")
_AUTO_APPROVAL = r"\b(?:automatic\w*|auto[- ]approv\w*|otomatik\w*|onay istemeden|onaysiz)\b"
_DIRECTION = r"\b(?:inwards?|ice|iceriye|merkeze|ic katman\w*|towards? the core|towards? the center)\b"
_DEPENDENCY = r"\b(?:depend\w*|bagiml\w*|referans\w*)\b"
_REPOSITORY = r"\b(?:repository\w*|depo arayuz\w*)\b"
_DEPENDENCY_INJECTION = r"\b(?:dependency injection|bagimlilik enjeksiyon\w*|bagimlilik ekleme|di|addscoped)\b"
_INTERFACE = r"\b(?:interface\w*|arayuz\w*|sozlesme\w*)\b"
_IMPLEMENTATION = r"\b(?:implement\w*|uygulama\w*|somut\w*)\b"
_LAYER = r"\b(?:application|domain|core|infrastructure|persistence|kalicilik|altyapi|katman\w*)\b"

_FEATURES = (
    ("CLAUDE.md", r"(?<![\w.])claude\.md(?![\w.])", r"\b(?:instruction\w*|talimat\w*|yonerge\w*|guidance|"
                                                       r"rules?|kural\w*|(?:project|persistent|always[- ]on) context|proje baglam\w*)\b"),
    ("Skills", r"\bskills?\b", r"\b(?:workflow\w*|knowledge|on[- ]demand|reus\w*|is akis\w*|bilgi\w*|uzman\w*)\b"),
    ("hooks", r"\bhooks?\b", r"\b(?:events?|automat\w*|trigger\w*|deterministic|olay\w*|tetik\w*|otomati\w*)\b"),
    ("MCP", r"\bmcp\b", r"\b(?:external|tools?|data|harici|dis|arac\w*|veri\w*)\b"),
)
_EVIDENCE_GAP = re.compile(
    r"\b(?:dogrulama\s+yapilamiyorsa|dogrulanamiyorsa|kanit\s+bulunamazsa|kanit\s+yoksa)\b"
    r"[^.!?\n]{0,90}\b(?:belirt\w*|yaz\w*|soyle\w*)\b"
    r"|\bif\b[^.!?\n]{0,80}\b(?:cannot be verified|can't be verified|"
    r"cannot verify|can't verify|no (?:qualifying )?evidence)\b[^.!?\n]{0,80}\b(?:state|say|report|explain)\b"
)
_PART_BOUNDARY = re.compile(
    r"(?<=[.!?;])\s+|\s+(?:and|ve)\s+(?=(?:how|what|why|when|which|where|hangi|nasil|neden|nerede)\b)",
    re.IGNORECASE,
)
_SOURCE_INSTRUCTION = re.compile(
    r"^(?:(?:use|cite|rely on|base (?:it|your answer) on|consult|only use) (?:only )?(?:the )?"
    r"(?:official|primary|first[- ]party|published)\b|(?:yalnizca )?(?:resm[iî]|birincil|yayimlanmis) "
    r"[^?]{0,90}\b(?:dayan\w*|kullan\w*|goster\w*|atif)\b)",
)
_STUDY_EVIDENCE = re.compile(r"\b(?:controlled|independent|stud(?:y|ies)|research|evidence|primary|"
                             r"kontrollu|bagimsiz|calisma\w*|arastirma\w*|kanit\w*|birincil)\b")
_STUDY_DETAILS = re.compile(r"\b(?:sample\w*|comparison group|control group|measurement\w*|effect size|"
                            r"orneklem\w*|grub\w*|olcu\w*|sonucu|yuzde|birincil arastirma)\b")


def permits_evidence_gap(question: str) -> bool:
    """The user explicitly accepts a finding limited to what could be verified."""
    return bool(_EVIDENCE_GAP.search(fold_text(question).replace("’", "'")))


def _substantive_parts(question: str) -> list[str]:
    return [part.strip() for part in _PART_BOUNDARY.split(question)
            if part.strip() and not _SOURCE_INSTRUCTION.search(fold_text(part.strip())) and not permits_evidence_gap(part)]


def is_conditional_evidence_question(question: str) -> bool:
    """A permitted evidence gap answers the question only when it is a single investigation."""
    parts = [fold_text(part) for part in _substantive_parts(question)]
    return bool(permits_evidence_gap(question) and parts and _STUDY_EVIDENCE.search(parts[0])
                and all(_STUDY_EVIDENCE.search(part) or _STUDY_DETAILS.search(part) for part in parts[1:]))


def research_requirements(question: str, *, article_comparison: bool = False) -> tuple[ResearchRequirement, ...]:
    """Keep omissions of requested technical entities, actions and source roles detectable."""
    text = fold_text(question).replace("’", "'")
    if "claude code" in text:
        if all(re.search(marker, text) for _, marker, _ in _FEATURES):
            return tuple(ResearchRequirement(f"Explain what {name} does and when to use it.", markers=(marker, purpose))
                         for name, marker, purpose in _FEATURES)
        if re.search(_PLAN_MODE, text) and re.search(_ACCEPT_EDITS, text):
            return (
                ResearchRequirement("State whether Plan Mode edits source files, and describe its planning role.",
                                    markers=(_PLAN_MODE, _NO_EDIT), contradictions=(_PLAN_EDITS,)),
                ResearchRequirement("State what Accept Edits allows to edit and how approval works.",
                                    markers=(_ACCEPT_EDITS, _AUTO_APPROVAL)),
            )
        if (re.search(r"\bmcp\b", text) and _PROJECT_SCOPE.search(text) and _MCP_SHARING.search(text)
                and not _LOCAL_ONLY.search(text)):
            return (
                ResearchRequirement("Name the exact project-scoped MCP server file `.mcp.json` and locate it in the project root.",
                                    markers=(_MCP_FILE, _PROJECT_ROOT)),
                ResearchRequirement("Explain sharing that project file with the team via version control.",
                                    markers=(_VERSION_CONTROL,)),
            )
    if article_comparison and re.search(_REPOSITORY, text) and "ef core" in text and "microsoft" in text:
        return (
            ResearchRequirement("Explain the article's inward layer dependency direction.",
                                "article_claim", (_DIRECTION, _DEPENDENCY)),
            ResearchRequirement("Attribute the article's repository interface and its implementation to the layers it actually specifies.",
                                "article_claim", (_REPOSITORY, _INTERFACE, _IMPLEMENTATION, _LAYER)),
            ResearchRequirement("Explain how the article connects its repository interface to the implementation at runtime.",
                                "article_claim", (_DEPENDENCY_INJECTION,)),
            ResearchRequirement("Compare the Microsoft guidance about repository layer placement and runtime dependency injection with the article.",
                                "source", (_REPOSITORY, _INTERFACE, _IMPLEMENTATION, _LAYER, _DEPENDENCY_INJECTION)),
        )
    if article_comparison:
        return (
            ResearchRequirement("Explain what the article itself says about the requested comparison.", "article_claim"),
            ResearchRequirement("Explain what the external source says and address the requested comparison."),
        )
    if is_conditional_evidence_question(question):
        return ()
    substantive = _substantive_parts(question)
    if len(substantive) > 6:
        substantive[5:] = [" ".join(substantive[5:])]
    return tuple(ResearchRequirement(part) for part in substantive) if len(substantive) > 1 else ()


def uncovered_requirements(
    parts: Sequence[ResearchRequirement], proof: Mapping[str, Sequence[GroundedClaim]], roles: Mapping[str, str],
    all_claims: Sequence[GroundedClaim] = (),
) -> list[str]:
    """A verifier cannot fulfill a named obligation with another topic or source role."""
    missing: list[str] = []
    retained = "\n".join(fold_text(claim.text).replace("’", "'") for claim in all_claims)
    for index, part in enumerate(parts, 1):
        answers: list[str] = []
        quotes: list[str] = []
        for claim in proof.get(f"R{index}", ()):
            matching = [quote for label, quote in zip(claim.labels, claim.quotes, strict=True)
                        if roles.get(label) == part.role]
            if matching:
                answers.append(claim.text)
                quotes.extend(matching)
        answer_text = fold_text(" ".join(answers)).replace("’", "'")
        quote_text = fold_text(" ".join(quotes)).replace("’", "'")
        if (not answers or any(re.search(marker, retained) for marker in part.contradictions)
                or any(not (re.search(marker, answer_text) and re.search(marker, quote_text))
                       for marker in part.markers)):
            missing.append(part.text)
    return missing
