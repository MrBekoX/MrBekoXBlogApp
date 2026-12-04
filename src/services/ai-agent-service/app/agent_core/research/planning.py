"""Makale iddiası çıkarma ve araştırma planı üretimi (plan A7 adım 2-3).

Deterministiktir: model çağrısı yapmaz. İddia = kod blokları ve başlıklar
dışındaki cümle; soruyla terim ilgisi A3/A4 ile aynı ``fold_text`` +
``salient_tokens`` normalizasyonuyla ölçülür [ENG-CONTEXT#C1]. Soru belirli
terim taşımıyorsa (genel soru sınıfı) belgenin kendi cümleleri iddia adayı
olur. Alt sorular sorudan ve ilk iddialardan sınırlı sayıda üretilir
(``BudgetPolicy.max_sub_questions``, politika üst sınırı runner'da uygulanır).
"""

from __future__ import annotations

import re

from ..content.anchors import fold_text
from ..models import ArticleSnapshot
from ..qa.text import is_generic_question, salient_tokens
from .models import ClaimRecord, ResearchFlowConfig

__all__ = ["build_sub_questions", "claim_search_text", "extract_claims", "is_article_comparison_question",
           "is_article_review_question", "iter_sentences", "question_focus_terms", "question_refinements", "research_terms"]

#: Cümle bölücü: satır sonu veya noktalama ile biter; önündeki boşluk yakalanır.
_SENTENCE_RE = re.compile(r"\s*([^\r\n]+?(?:[.!?](?=\s|$)|(?=\r?$)))", re.M)

#: Kod blokları ve markdown başlıkları iddia değildir.
_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_HEADING_RE = re.compile(r"(?m)^[ \t]*#{1,6}[^\n]*$")
_LINK_DESTINATION_RE = re.compile(
    r"(?<=\])\([ \t]*(?:<[^<>\r\n]{0,2048}>|(?:\\[^\r\n]|[^\s()\\]|\([^()\r\n]{0,256}\)){1,2048})"
    r"(?:[ \t]+(?:\"(?:\\[^\r\n]|[^\"\\\r\n]){0,512}\"|'(?:\\[^\r\n]|[^'\\\r\n]){0,512}'|\([^()\r\n]{0,512}\)))?"
    r"[ \t]*\)"
)
_EMPTY_LINK_RE = re.compile(r"\[([^\]\n]+)\]\(\)")
_WEB_URL_RE = re.compile(r"(?:https?://|www\.)[^\s)>\]]+", re.I)
_DOTTED_IDENTIFIER_RE = re.compile(r"\b[\w-]+(?:\.[\w-]+)+\b")
_QUESTION_FRAMING = frozenset({
    "acikla", "anlat", "arastir", "article", "belgeleri", "belgelerine", "belgelerle", "belgeler",
    "biri", "compare", "dayanan", "dayanarak", "dayan", "documentation", "docs", "edilecegini", "explain", "find", "her", "kaynaklari",
    "kaynaklara", "kaynaklarla", "kaynaklardan", "konuyu", "karsilastir", "makalede", "makaledeki", "makaleyi",
    "official", "post", "primary", "rehberiyle", "resmi", "source", "sources", "tercih", "yapilir", "yapar", "yariyor", "zaman",
    "yazidaki", "yazida", "yaziyi",
})
_ARTICLE_CLAIMS_RE = re.compile(
    r"\b(?:makale(?:deki|nin)?|yazi(?:daki|nin)?)\s+(?:\w+\s+){0,2}iddia\w*"
    r"|\b(?:article|post)\s+(?:\w+\s+){0,2}claims?\b"
    r"|\bclaims?\s+(?:in|of|from)\s+(?:the |this )?(?:article|post)\b"
)
_ARTICLE_VERIFICATION_RE = re.compile(
    r"\b(?:makaleyi|yaziyi)\b[^.!?\n]{0,96}\bdogrula\w*"
    r"|\b(?:fact[ -]?check|verify)\s+(?:(?:this|the|entire|whole)\s+){0,3}(?:article|post)\b"
)
_COMPARISON_RE = re.compile(r"\b(?:karsilastir\w*|kiyasla\w*|compar\w*|contrast\w*|versus)\b")
_ARTICLE_COMPARISON_SUBJECT_RE = re.compile(
    r"\b(?:makaleyi|yaziyi)\b"
    r"|\b(?:bu (?:makale|yazi)\w*|makaledeki|makalenin|yazidaki|yazinin)\b[^!?\n]{0,100}"
    r"\b(?:yaklasim\w*|orneg\w*|ornek\w*|yorum\w*|cozum\w*|tasarim\w*)\b"
    r"|\b(?:the|this) (?:article|post)(?:['’]s)? (?:approach|example|design|solution)\b"
    r"|\b(?:compare|contrast) (?:the|this) (?:article|post)\b"
)

_MIN_CLAIM_CHARS = 24


def iter_sentences(text: str) -> list[tuple[int, int, str]]:
    """Metni ofsetli cümlelere ayırır; kod bloğu ve başlık aralıklarını atlar.

    Dönen aralıklar orijinal metnin UTF-16-bağımsız Python karakter
    indeksleridir; kanıt ``char_start/char_end`` bu uzaydadır.
    """
    excluded: list[tuple[int, int]] = [
        (m.start(), m.end()) for m in _FENCE_RE.finditer(text)
    ] + [(m.start(), m.end()) for m in _HEADING_RE.finditer(text)]

    def excluded_overlap(start: int, end: int) -> bool:
        return any(start < b and end > a for a, b in excluded)

    sentences: list[tuple[int, int, str]] = []
    # A dot inside a Markdown link is not a sentence boundary. Keep offsets.
    masked = _LINK_DESTINATION_RE.sub(lambda match: " " * (len(match[0]) - 1) + ")", text)
    for match in _SENTENCE_RE.finditer(masked):
        raw = match.group(1)
        stripped = raw.strip()
        if len(" ".join(stripped.split())) < _MIN_CLAIM_CHARS:
            continue
        lead = len(raw) - len(raw.lstrip())
        char_start = match.start(1) + lead
        char_end = char_start + len(stripped)
        if excluded_overlap(char_start, char_end):
            continue
        sentences.append((char_start, char_end, text[char_start:char_end]))
    return sentences


def claim_search_text(text: str) -> str:
    """Use visible article text in a search query, without embedded destinations."""
    visible = _EMPTY_LINK_RE.sub(r"\1", _LINK_DESTINATION_RE.sub("()", text))
    return " ".join(_WEB_URL_RE.sub("", visible).split())


def research_terms(text: str) -> set[str]:
    visible = fold_text(claim_search_text(text))
    tokens = set(salient_tokens(visible, min_length=3)) | set(_DOTTED_IDENTIFIER_RE.findall(visible))
    return tokens - _QUESTION_FRAMING


def question_focus_terms(question: str, title: str) -> set[str]:
    """Keep terms that distinguish the requested topic from the article title."""
    return research_terms(question) - research_terms(title)


def is_article_review_question(question: str) -> bool:
    """Recognize requests to review the article or verify its claims as a whole."""
    folded = fold_text(question)
    return is_generic_question(question) or bool(_ARTICLE_CLAIMS_RE.search(folded) or _ARTICLE_VERIFICATION_RE.search(folded))


def is_article_comparison_question(question: str) -> bool:
    """Know when the specific question asks to compare the article itself."""
    folded = fold_text(question)
    return bool(_ARTICLE_COMPARISON_SUBJECT_RE.search(folded) and _COMPARISON_RE.search(folded))


def question_refinements(question: str, language: str) -> list[str]:
    """Plan one primary-source retry, then distinguish substantive question clauses."""
    is_tr = language.casefold().startswith("tr")
    primary = ("Konuya doğrudan yanıt veren birincil kaynakları bul." if is_tr
               else "Find primary sources that directly answer the question.")
    focus = "Özellikle şu kısmı araştır:" if is_tr else "Focus on this specific part:"
    head = claim_search_text(question)
    clauses = [claim_search_text(sentence) for _, _, sentence in iter_sentences(question)
               if len(research_terms(sentence)) >= 3]
    variants = [f"{head} {primary}"]
    if len(clauses) > 1:
        variants.extend(f"{head} {focus} {clause}" for clause in clauses)
    # Native search accepts up to 2 KiB of UTF-8 input; extra queries should not
    # consume a permit merely to reject an expanded version of the first query.
    return [query for query in dict.fromkeys(variants) if len(query.encode("utf-8")) <= 2048]


def extract_claims(
    snapshot: ArticleSnapshot,
    question: str,
    *,
    config: ResearchFlowConfig | None = None,
) -> list[ClaimRecord]:
    """Makaleden soruyla ilgili iddiaları çıkarır; sayaç ve aralık sınırlıdır.

    Genel sorular makalenin tamamından örneklenir. Makalenin başlığındaki
    ortak terimler dışında bir konu sorulursa, iddia bu konuya da değinmelidir.
    """
    flow_config = config or ResearchFlowConfig()
    question_tokens = research_terms(question)
    focus_tokens = question_focus_terms(question, snapshot.title)
    article_review = is_article_review_question(question)

    scored: list[tuple[int, int, int, int, str]] = []
    for char_start, char_end, text in iter_sentences(snapshot.content):
        tokens = research_terms(text)
        scored.append((len(question_tokens & tokens), len(focus_tokens & tokens), char_start, char_end, text))

    if article_review:
        relevant = [item for item in scored if item[0] >= flow_config.min_claim_overlap]
        chosen = scored if is_generic_question(question) else relevant or scored
    else:
        min_overlap = min(flow_config.min_claim_overlap, len(question_tokens))
        chosen = [item for item in scored if min_overlap and item[0] >= min_overlap and (not focus_tokens or item[1])]
        chosen.sort(key=lambda item: (-item[1], -item[0], item[2]))
    chosen = chosen[:flow_config.max_claims]

    claims: list[ClaimRecord] = []
    for index, (_, _, char_start, char_end, text) in enumerate(chosen):
        claims.append(
            ClaimRecord(
                claim_id=f"claim:{snapshot.article_id}:{snapshot.article_revision}:{index}",
                article_id=snapshot.article_id,
                article_revision=snapshot.article_revision,
                text=text[:2000],
                char_start=char_start,
                char_end=min(char_end, char_start + 2000),
            )
        )
    return claims


def build_sub_questions(
    question: str,
    claims: list[ClaimRecord],
    *,
    max_sub_questions: int,
    language: str,
) -> list[str]:
    """Araştırma alt sorularını üretir: soru + iddia doğrulama soruları (sınırlı).

    Plan A7: "ResearchPlan ve sınırlı alt sorular üret" — üst sınır politika
    ``max_sub_questions`` (varsayılan 4); ilk soru kullanıcının sorusudur.
    """
    questions = [question.strip()]
    is_tr = language.casefold().startswith("tr")
    for claim in claims[: max(max_sub_questions - 1, 0)]:
        text = claim_search_text(claim.text)
        if not text:
            continue
        if is_tr:
            questions.append(f"Makaledeki şu iddia güncel kaynaklarla uyumlu mu: {text}")
        else:
            questions.append(
                f"Is this article claim consistent with current sources: {text}"
            )
    return questions[:max_sub_questions]
