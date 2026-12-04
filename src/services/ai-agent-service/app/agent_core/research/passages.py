"""Small, verbatim evidence windows for a focused research question."""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice

from ..content.anchors import fold_text
from .planning import research_terms

_WINDOW_CHARS = 560
_PAGE_CANDIDATES = 24
_LINE = re.compile(r"[^\r\n]+")
_WORD = re.compile(r"\w+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_ACRONYM = re.compile(r"\b[A-Z][A-Z0-9]{1,7}\b")
_ACTION = re.compile(
    r"\b(?:always[- ]on|on[- ]demand|at runtime|depend\w*|point\w*|implement\w*|connect\w*|"
    r"share\w*|commit\w*|raises?|allow\w*|prevent\w*|cannot|automati\w*|belong\w*|"
    r"load\w*|run(?:s|ning)?|trigger\w*|used?|requires?|define\w*|store\w*|place\w*|"
    r"bagiml\w*|uygula\w*|paylas\w*|bagla\w*|izin\w*|engell\w*|calistir\w*)\b"
)
_BEHAVIOR = re.compile(
    r"\b(?:cannot|can only|may not|must(?: not)?|disallow\w*|deny|restricted|automatically|"
    r"is (?:allowed|located|stored|defined)|are (?:allowed|located|stored|defined)|"
    r"izin ver\w*|yapamaz|degistiremez|sinirlan\w*)\b"
)
_TURKISH_STEMS = (
    ("arkadas", "team"), ("ayari", "configuration"), ("bagiml", "dependency"), ("baglani", "connect"),
    ("baglan", "connect"), ("bilesen", "component"), ("calisma", "runtime"), ("depoda", "repository"),
    ("dosya", "file"), ("duzenle", "edit"), ("ekip", "team"), ("erisim", "access"), ("etkin", "enable"),
    ("gorev", "use"), ("iletis", "connect"), ("izin", "permission"), ("katman", "layer"),
    ("kapsam", "scope"), ("kok", "root"), ("komut", "command"), ("kullanici", "user"), ("kullan", "use"),
    ("karsilastir", "compare"), ("orneklem", "sample"), ("otomati", "automatic"), ("paylas", "share"),
    ("proje", "project"), ("sunucu", "server"), ("surum", "version"), ("tetik", "trigger"),
    ("uygulam", "implementation"), ("yapilandir", "configuration"), ("arayuz", "interface"),
    ("yerel", "local"), ("yonu", "direction"),
)
_WORD_FORMS = {
    "accepts": "accept", "accepting": "accept", "automatically": "automatic",
    "config": "configuration", "configured": "configuration", "configures": "configuration",
    "connects": "connect", "connecting": "connect", "edited": "edit", "editing": "edit",
    "implements": "implementation", "implemented": "implementation", "scoped": "scope",
    "shared": "share", "sharing": "share",
}
_SOFT_TERMS = frozenset({"application", "architecture", "background", "feature", "mode", "reference", "use", "which"})


@dataclass(frozen=True)
class QuestionPage:
    source_id: str
    text: str
    priority_rank: int


@dataclass(frozen=True)
class QuestionPassage:
    source_id: str
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class _Candidate:
    page: QuestionPage
    start: int
    end: int
    facets: frozenset[str]
    relevance: int
    has_answer_signal: bool
    scope_rank: int


def _canonical_word(word: str) -> str:
    if word in _WORD_FORMS:
        return _WORD_FORMS[word]
    for stem, canonical in _TURKISH_STEMS:
        if word.startswith(stem):
            return canonical
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _features(text: str) -> tuple[set[str], set[str]]:
    terms = research_terms(text)
    terms.update(fold_text(word) for word in _ACRONYM.findall(text))
    tokens = {_canonical_word(value) for value in terms}
    word_stream = [_canonical_word(value) for value in _WORD.findall(fold_text(_CAMEL.sub(" ", text)))]
    phrases = {f"{left} {right}" for left, right in zip(word_stream, word_stream[1:])
               if left in tokens and right in tokens}
    # Camel-case configuration values often spell a named option as one token.
    for word in _WORD.findall(text):
        parts = [_canonical_word(fold_text(part)) for part in _CAMEL.split(word)]
        if len(parts) > 1:
            tokens.update(parts)
            phrases.update(f"{left} {right}" for left, right in zip(parts, parts[1:]))
    return tokens, phrases


def _line_spans(text: str, window: int) -> Iterator[tuple[int, int]]:
    for match in _LINE.finditer(text):
        start, end = match.span()
        while end - start > window:
            boundary = text.rfind(" ", start + window // 2, start + window)
            stop = boundary if boundary >= 0 else start + window
            yield start, stop
            start = stop + int(stop == boundary)
        if text[start:end].strip():
            yield start, end


def _nearby_lines(spans: Iterator[tuple[int, int]]):
    pending = deque(islice(spans, 4))
    previous = None
    while pending:
        current = pending.popleft()
        yield previous, current, pending
        previous = current
        following = next(spans, None)
        if following is not None:
            pending.append(following)


def _is_heading(text: str) -> bool:
    text = text.strip()
    return 0 < len(text) <= 95 and len(text.split()) <= 10 and not text.endswith((".", "!", "?", ";"))


def _page_candidates(
    page: QuestionPage, terms: set[str], focus: set[str], phrases: set[str], scopes: set[str], window: int,
) -> list[_Candidate]:
    text = page.text
    candidates: list[_Candidate] = []
    recent_offsets: deque[tuple[int, int]] = deque(maxlen=8)

    @lru_cache(maxsize=16)
    def features(start: int, end: int) -> tuple[set[str], set[str]]:
        return _features(text[start:end])

    for previous, current, following in _nearby_lines(_line_spans(text, window)):
        start, end = current
        tokens, compounds = features(start, end)
        if not (tokens & terms or compounds & phrases):
            continue
        heading = current
        if previous and previous[1] + 12 >= start and end - previous[0] <= window:
            if _is_heading(text[previous[0]:previous[1]]):
                heading = previous
                start = previous[0]
        for offset, (next_start, next_end) in enumerate(following):
            # A blank paragraph break is not a reason to carry adjacent prose
            # into the proof window. A short heading may introduce its body.
            allowed_gap = 2 if not offset and _is_heading(text[heading[0]:heading[1]]) else 1
            if next_start - end > allowed_gap or next_end - start > window:
                break
            if offset and _is_heading(text[next_start:next_end]):
                break
            end = next_end
        if (start, end) in recent_offsets:
            continue
        recent_offsets.append((start, end))
        excerpt = text[start:end]
        words, compounds = features(start, end)
        shared = words & terms
        phrase_hits = compounds & phrases
        focus_hits = shared & focus
        if (not focus_hits and not phrase_hits) or (len(shared) < min(2, len(terms)) and not phrase_hits):
            continue
        folded_excerpt = fold_text(excerpt)
        actions = len({_canonical_word(word) for word in _ACTION.findall(folded_excerpt)})
        described_behavior = len(set(_BEHAVIOR.findall(folded_excerpt)))
        heading_words, heading_phrases = features(*heading) if _is_heading(text[heading[0]:heading[1]]) else (set(), set())
        heading_hits = len(heading_words & focus)
        section_scopes = {phrase for phrase in heading_phrases if phrase.endswith(" scope")}
        has_answer_signal = bool(actions or described_behavior)
        scope_rank = 0
        if scopes and section_scopes and has_answer_signal and end - start > heading[1] - heading[0]:
            scope_rank = 1 if scopes & section_scopes else -1
        facets = frozenset((focus_hits - _SOFT_TERMS) | phrase_hits)
        # Definition and procedure signals distinguish an answer-bearing body
        # from a nav link that only repeats the same product and feature names.
        relevance = (8 * len(focus_hits) + 2 * len(shared) + 5 * len(phrase_hits) + 4 * min(actions, 6)
                     + 3 * heading_hits + 18 * min(described_behavior, 3))
        candidates.append(_Candidate(page, start, end, facets, relevance, has_answer_signal, scope_rank))
        if len(candidates) == 2 * _PAGE_CANDIDATES:
            candidates.sort(key=lambda candidate: (-candidate.scope_rank, not candidate.has_answer_signal,
                -candidate.relevance, candidate.start))
            del candidates[_PAGE_CANDIDATES:]
    return sorted(candidates, key=lambda candidate: (-candidate.scope_rank, not candidate.has_answer_signal,
        -candidate.relevance, candidate.start))[:_PAGE_CANDIDATES]


def select_question_passages(
    question: str, article_title: str, pages: Sequence[QuestionPage], *, max_passages: int = 5, max_total_chars: int = 2400,
) -> list[QuestionPassage]:
    """Choose diverse contiguous evidence windows, never rewritten or stitched prose."""
    if max_passages < 1 or max_total_chars < 1:
        return []
    terms, phrases = _features(question)
    title_terms, title_phrases = _features(article_title)
    focus = terms - title_terms or terms
    phrases -= title_phrases
    if not terms:
        return []
    window = min(_WINDOW_CHARS, max_total_chars)
    scopes = {phrase for phrase in phrases if phrase.endswith(" scope")}
    candidates = [candidate for page in pages for candidate in _page_candidates(page, terms, focus, phrases, scopes, window)]
    if any(candidate.scope_rank > 0 for candidate in candidates):
        # A page for a different explicit scope is not corroboration for the requested scope.
        candidates = [candidate for candidate in candidates if candidate.scope_rank >= 0]
    selected: list[QuestionPassage] = []
    covered: set[str] = set()
    remaining = max_total_chars
    while candidates and len(selected) < max_passages:
        best = max(candidates, key=lambda candidate: (
            candidate.scope_rank, candidate.has_answer_signal, candidate.relevance + 8 * len(candidate.facets - covered),
            -candidate.page.priority_rank, -candidate.start,
        ))
        selected.append(QuestionPassage(best.page.source_id, best.start, best.end, best.page.text[best.start:best.end]))
        remaining -= best.end - best.start
        covered.update(best.facets)
        candidates = [candidate for candidate in candidates if candidate.end - candidate.start <= remaining
            and (candidate.page.source_id != best.page.source_id or candidate.start >= best.end or candidate.end <= best.start)]
    return selected
