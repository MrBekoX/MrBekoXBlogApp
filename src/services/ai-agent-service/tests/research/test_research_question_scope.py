"""Claim selection stays scoped to the selected article question."""

import asyncio
import json
from datetime import datetime, timezone

import pytest

from agent_core.grounding import split_answer
from agent_core.models import ArticleSnapshot, BudgetProfile, ExecutionContext, RunStatus, compute_content_hash
from agent_core.ports import ModelResponse, ModelUsage, WebSearchResult
from agent_core.research.planning import build_sub_questions, extract_claims
from agent_core.research.runner import run_deep_research
from agent_core.web.fetch import HttpFetcher
from agent_core.web.models import FetchedContent
from agent_core.web.settings import WebToolSettings
from agent_core.web.tools import build_web_tools


QUESTION = "Bu yazıdaki Claude Code Plan Mode ne işe yarıyor? Resmî Claude Code belgelerine dayanarak açıkla."
MULTI_PART_QUESTION = f"{QUESTION} Ayrıca bu modda hangi kabuk komutlarına izin verildiğini açıkla."
MODS_STATEMENT = "Claude Code Mods, kullanıcıların aracın görünümünü ve terminal ayarlarını özelleştirmesini sağlar."
MODS_BODY = (
    f"{MODS_STATEMENT}\n\n"
    "Claude Code Mods farklı yazı stilleri, renkler ve durum satırı seçenekleri sunar.\n\n"
    "Kurulum ayrıntıları için [Claude Code Mods belgelerine](https://docs.example.org/claude-code/mods) bakabilirsiniz."
)
PLAN_MODE_STATEMENT = (
    "Claude Code Plan Mode, dosyalarda değişiklik yapmadan önce projeyi inceler ve bir uygulama planı hazırlar."
)
DOCS_URL = "https://code.claude.com/docs/en/common-workflows"
DOCS_EXCERPT = "In Plan Mode, the assistant explores the codebase and prepares an implementation plan without editing files."
DOCS_OVERVIEW = "Claude Code offers an interactive terminal interface for software development workflows."
DOCS_BACKGROUND = (
    "The reference pages are grouped by audience and task. Readers may begin with the installation guide or browse "
    "the glossary for definitions. Release notes are maintained separately and describe changes to published versions. "
    "The support section lists frequently asked questions, links to troubleshooting articles and explains how to report an issue."
)
ANSWER = "Claude Code Plan Mode, dosyaları değiştirmeden kod tabanını inceler ve bir uygulama planı hazırlar."
EXTRA = "Bu çalışma akışları için ek bir özet de sağlanır."


def snapshot(body: str) -> ArticleSnapshot:
    return ArticleSnapshot(article_id="claude-code-mods", article_revision=1, slug="claude-code-mods",
        title="Claude Code Mods: customization", language="tr", content=body, content_hash=compute_content_hash(body),
        fetched_at=datetime(2026, 12, 4, 12, tzinfo=timezone.utc))


def test_explicit_plan_mode_question_does_not_research_unrelated_mods_claims():
    claims = extract_claims(snapshot(MODS_BODY), QUESTION)

    assert claims == []


def test_no_article_claim_match_still_produces_the_primary_research_question():
    assert build_sub_questions(QUESTION, [], max_sub_questions=4, language="tr") == [QUESTION]


def test_later_plan_mode_statement_is_selected_from_the_original_article():
    body = f"{MODS_BODY}\n\n{PLAN_MODE_STATEMENT}"

    claims = extract_claims(snapshot(body), QUESTION)

    assert claims and claims[0].text == PLAN_MODE_STATEMENT
    assert body[claims[0].char_start:claims[0].char_end] == PLAN_MODE_STATEMENT


def test_whole_article_summary_keeps_article_claims():
    question = "Bu makaleyi özetle."

    claims = extract_claims(snapshot(MODS_BODY), question)

    assert any(claim.text == MODS_STATEMENT for claim in claims)
    sub_questions = build_sub_questions(question, claims, max_sub_questions=4, language="tr")
    assert sub_questions[0] == question and len(sub_questions) > 1


@pytest.mark.parametrize(("question", "supports_question", "answers_all_parts", "earlier_boilerplate", "discarded_extra"), [
    (QUESTION, True, True, False, False),
    (QUESTION, False, False, False, False),
    (MULTI_PART_QUESTION, True, False, False, False),
    (QUESTION, True, True, True, False),
    (QUESTION, True, True, False, True),
], ids=["official-quote", "unrelated-page", "only-first-part-answered", "focus-outranks-earlier-boilerplate",
        "rechecks-only-retained-answer"])
def test_unrelated_article_research_uses_only_web_evidence_that_answers_the_question(
    monkeypatch, question, supports_question, answers_all_parts, earlier_boilerplate, discarded_extra,
):
    article = snapshot(MODS_BODY)
    context = ExecutionContext(run_id="question-scope", conversation_id="research", question=question, language="tr",
        article_id=article.article_id, article_revision=article.article_revision, article_content_hash=article.content_hash,
        article_snapshot=article, budget_profile=BudgetProfile(name="test", max_web_search_calls=2, max_tool_calls=12,
            max_model_calls=8, max_total_tokens=16000, max_duration_seconds=30))
    page_text = DOCS_EXCERPT if supports_question else (
        "Session history groups messages by date and exposes recent conversations on its home page."
    )
    if earlier_boilerplate:
        # Both sentences match two terms (Claude Code vs. Plan Mode). Keep the
        # answer beyond the surrounding-window limit of the introductory match.
        page_text = f"{DOCS_OVERVIEW}\n\n{DOCS_BACKGROUND}\n\n{page_text}"
    fetched: list[str] = []
    verified_quotes: list[str] = []
    verification_segments: list[list[str]] = []
    draft = f"{ANSWER} {EXTRA}" if discarded_extra else ANSWER

    class Search:
        async def search(self, query, *, max_results, cancel):
            assert "Plan Mode" in query
            return [WebSearchResult(url=DOCS_URL, title="Claude Code documentation", retrieved_at=article.fetched_at)]

    async def fetch(self, url, *, cancel, deadline):
        fetched.append(url)
        assert url == DOCS_URL
        return FetchedContent(requested_url=url, final_url=url, status_code=200, content_type="text/plain",
            body=page_text.encode(), fetched_at=article.fetched_at)

    def response(text):
        return ModelResponse(text=text, usage=ModelUsage(prompt_tokens=100, completion_tokens=35),
            finished_at=article.fetched_at)

    class Model:
        async def stream_complete(self, request, *, cancel, on_delta):
            if supports_question:
                assert DOCS_EXCERPT in request.prompt
                assert MODS_STATEMENT not in request.prompt
                if earlier_boilerplate:
                    assert DOCS_OVERVIEW not in request.prompt
                return response(draft)
            return response("Okunan kaynak sorunun yanıtını içermiyor.")

        async def complete(self, request, *, cancel):
            assert request.metadata["flow"] == "evidence_verification"
            assert "answers_question" in request.system
            payload = json.loads(request.prompt)
            assert payload["question"] == question
            texts = [item["text"] for item in payload["segments"]]
            first_check = not verification_segments
            verification_segments.append(texts)
            bindings = []
            if supports_question:
                [source] = [source for source in payload["sources"] if DOCS_EXCERPT in source["text"]]
                assert DOCS_URL in source["urls"]
                assert texts == [item.text for item in split_answer(draft if first_check else ANSWER)]
                verified_quotes.append(DOCS_EXCERPT)
                bindings = [{"source": source["id"], "quote": DOCS_EXCERPT}]
            verdict = {"segments": [{"id": item["id"], "supported": supports_question,
                "answers_question": supports_question, "evidence": bindings} for item in payload["segments"]]}
            if discarded_extra and first_check:
                verdict["segments"][1] = {"id": payload["segments"][1]["id"], "supported": True,
                    "answers_question": False, "evidence": [{"source": source["id"],
                        "quote": "This sentence does not occur in the source excerpt."}]}
            if "answers_all_parts" in request.system:
                verdict["answers_all_parts"] = answers_all_parts and not (discarded_extra and first_check)
            return response(json.dumps(verdict))

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    result = asyncio.run(run_deep_research(context, None, model=Model(),
        web_tools=lambda guard: build_web_tools(guard, WebToolSettings(), search_provider=Search())))

    assert fetched and set(fetched) == {DOCS_URL}
    assert result.outcome.status is (RunStatus.COMPLETED if answers_all_parts else RunStatus.PARTIAL)
    if supports_question:
        assert ANSWER in result.outcome.report
        assert [citation.url for citation in result.outcome.citations] == [DOCS_URL]
        expected_segments = [[ANSWER, EXTRA], [ANSWER]] if discarded_extra else [[ANSWER]]
        assert verification_segments == expected_segments
        assert verified_quotes == [DOCS_EXCERPT] * len(expected_segments)
        assert EXTRA not in result.outcome.report
        if not answers_all_parts:
            assert question in result.outcome.unresolved_questions
    else:
        assert result.outcome.citations == []
        assert ANSWER not in result.outcome.report
