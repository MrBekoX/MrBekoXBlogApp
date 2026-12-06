"""Claim selection stays scoped to the selected article question."""

import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from agent_core.grounding import GroundingEvidence, split_answer
from agent_core.models import ArticleSnapshot, BudgetProfile, ExecutionContext, RunStatus, compute_content_hash
from agent_core.ports import ModelResponse, ModelUsage, WebSearchResult
from agent_core.research.models import ClaimEvidenceRecord, ClaimRecord, SourceLedgerEntry, SupportKind
from agent_core.research.nodes import _documented_answer, _focused_summary_request, build_research_user_prompt
from agent_core.research.planning import build_sub_questions, extract_claims, is_article_comparison_question, is_article_review_question
from agent_core.research.requirements import ResearchRequirement
from agent_core.research.runner import run_deep_research
from agent_core.state.artifacts import InMemoryArtifactStore
from agent_core.web.fetch import HttpFetcher
from agent_core.web.models import FetchedContent
from agent_core.web.settings import WebToolSettings
from agent_core.web.source_policy import official_documentation_urls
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
PLAN_MODE_SIDE_CLAIM = "Claude Code Plan Mode, gözden geçirme notlarının bir oturumda saklanmasına yardımcı olur."
SIDE_CLAIM_EVIDENCE = "In Plan Mode, the assistant stores review notes for the duration of a session."
DOCS_URL = "https://code.claude.com/docs/en/permissions"
DOCS_EXCERPT = "In Plan Mode, the assistant explores the codebase and prepares an implementation plan without editing files."
DOCS_OVERVIEW = "Claude Code offers an interactive terminal interface for software development workflows."
DOCS_BACKGROUND = (
    "The reference pages are grouped by audience and task. Readers may begin with the installation guide or browse "
    "the glossary for definitions. Release notes are maintained separately and describe changes to published versions. "
    "The support section lists frequently asked questions, links to troubleshooting articles and explains how to report an issue."
)
ANSWER = "Claude Code Plan Mode, dosyaları değiştirmeden kod tabanını inceler ve bir uygulama planı hazırlar."
EXTRA = "Bu çalışma akışları için ek bir özet de sağlanır."
ONION_QUESTION = (
    "Bu yazıdaki .NET Onion Architecture yaklaşımında Domain, Application ve Infrastructure arasındaki bağımlılık "
    "yönünü açıkla. EF Core kullanan bir repository’nin arayüzü ve uygulaması hangi katmanlarda yer alır ve çalışma "
    "zamanında nasıl bağlanır? Microsoft’un mimari rehberiyle karşılaştır."
)
PROMPT_TEST_BUDGET = BudgetProfile(name="test", max_model_calls=1, max_total_tokens=1024, max_duration_seconds=10)


def snapshot(body: str) -> ArticleSnapshot:
    return ArticleSnapshot(article_id="claude-code-mods", article_revision=1, slug="claude-code-mods",
        title="Claude Code Mods: customization", language="tr", content=body, content_hash=compute_content_hash(body),
        fetched_at=datetime(2026, 12, 4, 12, tzinfo=timezone.utc))


def test_focused_research_keeps_question_evidence_and_required_points_in_json_fields():
    marker = 'Örnek "kayıt"\n---\n{değer}'
    context = ExecutionContext(run_id="research-structure", conversation_id="research",
        question=f"Bu bölüm neyi açıklar? {marker}", language="tr", budget_profile=PROMPT_TEST_BUDGET)
    article = GroundingEvidence(label="article-1", text=f"Makale örneği {marker}", role="article_claim")
    web = GroundingEvidence(label="web-1", text=f"Belge örneği {marker}",
        urls=("https://example.org/docs?sample=1#reference",))
    requirement = ResearchRequirement(text=f"Örneğin kapsamı {marker}", role="article_claim")

    request = _focused_summary_request({"context": context}, (article, web), (requirement,), repair=True)

    assert request.prompt.startswith("{"), "Research data must be a single JSON object"
    assert json.loads(request.prompt) == {
        "question": context.question,
        "evidence": [
            {"label": "article-1", "scope": "article", "text": article.text},
            {"label": "web-1", "scope": "web", "text": web.text, "source": "example.org/docs"},
        ],
        "required_points": [{"text": requirement.text, "role": "article_claim"}],
    }
    assert marker not in request.system
    assert "The previous draft did not verify" in request.system


def test_article_review_serializes_claims_and_only_decisive_evidence():
    marker = 'Örnek "not"\n---\n{değer}'
    context = ExecutionContext(run_id="review-structure", conversation_id="research",
        question="Makalede hangi görüş ele alınıyor?", language="tr", budget_profile=PROMPT_TEST_BUDGET)
    claim = ClaimRecord(claim_id="claim-1", article_id="article-1", article_revision=1,
        text=f"Makaledeki görüş {marker}", char_start=0, char_end=50)
    evidence = ClaimEvidenceRecord(evidence_id="evidence-1", claim_id="claim-1", source_id="web-1",
        url="https://example.org/docs", excerpt=f"Kaynak metni {marker}", char_start=0, char_end=50,
        source_content_hash="a" * 64, support=SupportKind.SUPPORTS, rationale="İlgili açıklama")
    unclear = evidence.model_copy(update={"evidence_id": "evidence-2", "source_id": "web-2",
        "excerpt": "Sonucu belirsiz kaynak", "support": SupportKind.UNCLEAR})

    prompt = build_research_user_prompt({"context": context, "claims": [claim], "evidence": [evidence, unclear]})

    assert prompt.startswith("{"), "Research data must be a single JSON object"
    assert json.loads(prompt) == {
        "question": context.question,
        "claims": {"claim-1": claim.text},
        "evidence": [{"label": "web-1", "scope": "web", "claim_id": "claim-1",
            "support": "supports", "text": evidence.excerpt}],
    }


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


def test_claim_relevance_preserves_dotted_identifiers_without_matching_link_destinations():
    question = "Claude Code’da CLAUDE.md ve hooks hangi ayrı görevleri üstlenir?"
    identifier_sentence = "The `CLAUDE.md` file provides project-specific instructions for every session."
    other_sentence = "Claude Code installation is described in the [setup notes](https://docs.example.org/hooks/CLAUDE.md)."
    body = f"{other_sentence}\n\n{identifier_sentence}"
    article = snapshot(body).model_copy(update={"title": "Claude Code context components"})

    claims = extract_claims(article, question)

    assert [claim.text for claim in claims] == [identifier_sentence]
    assert body[claims[0].char_start:claims[0].char_end] == identifier_sentence


@pytest.mark.parametrize("destination", [
    "https://docs.example.org/native/path-reference",
    '/private-looking-example/path?fixture=only-title "Example documentation"',
    "<example/angle-path> 'Example title'",
])
def test_claim_search_keeps_the_visible_link_label_without_the_article_link_destination(destination):
    statement = f"Queue configuration uses the [project settings]({destination})."
    article = snapshot(statement).model_copy(update={"title": "Queue configuration"})
    question = "How does queue configuration use project settings?"

    [claim] = extract_claims(article, question)
    _, refinement = build_sub_questions(question, [claim], max_sub_questions=2, language="en")

    assert claim.text == statement
    assert "project settings" in refinement
    assert destination not in refinement


@pytest.mark.parametrize("question", ["Bu makaleyi resmî kaynaklarla doğrula", "Fact-check this article against official sources"])
def test_explicit_whole_article_verification_keeps_article_claims(question):
    assert is_article_review_question(question)
    assert any(claim.text == MODS_STATEMENT for claim in extract_claims(snapshot(MODS_BODY), question))


def test_compare_an_article_approach_requires_article_evidence_but_two_web_concepts_do_not():
    assert is_article_comparison_question(ONION_QUESTION)
    assert not is_article_review_question(ONION_QUESTION)
    assert not is_article_comparison_question(
        "Bu yazıdaki Claude Code Plan Mode ile Accept Edits modlarını dosya düzenleme izinleri açısından karşılaştır. "
        "Her modda Claude kaynak dosyalarını düzenleyebilir mi? Resmî Claude Code izin belgelerine dayan.")


@pytest.mark.parametrize("issue", [None, "wrong-article-quote", "wrong-web-quote", "source-hash-drift"])
def test_documented_comparison_requires_exact_verified_articles_and_web_bindings(monkeypatch, issue):
    article = snapshot("The article distinguishes Application repository interfaces from Persistence implementations.")
    run_id = "documented-repository-proof"
    artifacts = InMemoryArtifactStore()
    sources = []
    documents = official_documentation_urls(ONION_QUESTION)
    assert len(documents) == 2
    quote = "The application uses dependency injection to connect an interface to a concrete infrastructure implementation."
    for index, url in enumerate(documents):
        text = f"{quote} Source edition {index + 1}."
        artifact = artifacts.put(run_id, "source_page", text, created_at=article.fetched_at)
        content_hash = compute_content_hash("different material" if issue == "source-hash-drift" and index == 0 else text)
        sources.append(SourceLedgerEntry(source_id=f"official-{index}", url=url, final_url=url,
            accessed_at=article.fetched_at, content_hash=content_hash, artifact_id=artifact.artifact_id))
    proof = SimpleNamespace(answer="Comparison from verified sources.",
        article_quotes=("Absent article quote" if issue == "wrong-article-quote" else article.content,),
        web_quotes=((documents[0], "Absent official quote" if issue == "wrong-web-quote" else quote),))
    monkeypatch.setattr("agent_core.research.nodes.build_documented_repository_comparison", lambda *args: proof)
    context = SimpleNamespace(question=ONION_QUESTION, run_id=run_id, language="tr")
    result = _documented_answer({"context": context, "snapshot": article, "sources": sources},
                                SimpleNamespace(tasks=SimpleNamespace(artifacts=artifacts)))
    if issue is None:
        assert result == (proof.answer, [sources[0]], True)
    else:
        assert result is None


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

    async def fetch(self, url, *, cancel, deadline, url_policy=None):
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
                payload = json.loads(request.prompt)
                excerpts = [item["text"] for item in payload["evidence"]]
                assert any(DOCS_EXCERPT in text for text in excerpts)
                assert all(MODS_STATEMENT not in text for text in excerpts)
                assert not payload.get("claims")
                if earlier_boilerplate:
                    assert all(DOCS_OVERVIEW not in text for text in excerpts)
                return response(draft)
            return response("Okunan kaynak sorunun yanıtını içermiyor.")

        async def complete(self, request, *, cancel):
            if request.metadata["flow"] == "article_research":
                return response(ANSWER)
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
            if payload.get("required_parts"):
                assert question == MULTI_PART_QUESTION
                verdict["part_coverage"] = {"R1": [payload["segments"][0]["id"]], "R2": []}
            return response(json.dumps(verdict))

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    result = asyncio.run(run_deep_research(context, None, model=Model(),
        web_tools=lambda guard: build_web_tools(guard, WebToolSettings(), search_provider=Search())))

    assert fetched and set(fetched) == {DOCS_URL}
    assert result.outcome.status is (RunStatus.COMPLETED if answers_all_parts else RunStatus.PARTIAL)
    if supports_question:
        assert ANSWER in result.outcome.report
        assert [citation.url for citation in result.outcome.citations] == [DOCS_URL]
        expected_segments = [[ANSWER, EXTRA], [ANSWER]] if discarded_extra else (
            [[ANSWER], [ANSWER]] if question == MULTI_PART_QUESTION else [[ANSWER]])
        assert verification_segments == expected_segments
        assert verified_quotes == [DOCS_EXCERPT] * len(expected_segments)
        assert EXTRA not in result.outcome.report
        if not answers_all_parts:
            assert any("kabuk komutlarına" in part for part in result.outcome.unresolved_questions)
    else:
        assert result.outcome.citations == []
        assert ANSWER not in result.outcome.report


@pytest.mark.parametrize("supports_primary", [True, False], ids=["direct-question-proof", "only-article-side-claim"])
def test_question_evidence_is_checked_independently_of_coexisting_article_claims(monkeypatch, supports_primary):
    article = snapshot(f"{MODS_BODY}\n\n{PLAN_MODE_SIDE_CLAIM}")
    context = ExecutionContext(run_id="mixed-evidence", conversation_id="research", question=QUESTION, language="tr",
        article_id=article.article_id, article_revision=article.article_revision, article_content_hash=article.content_hash,
        article_snapshot=article, budget_profile=BudgetProfile(name="test", max_web_search_calls=2, max_tool_calls=12,
            max_model_calls=8, max_total_tokens=16000, max_duration_seconds=30))
    page_text = DOCS_EXCERPT if supports_primary else SIDE_CLAIM_EVIDENCE
    asked_for_direct_proof = []

    class Search:
        async def search(self, query, *, max_results, cancel):
            return [WebSearchResult(url=DOCS_URL, title="Claude Code documentation", retrieved_at=article.fetched_at)]

    async def fetch(self, url, *, cancel, deadline, url_policy=None):
        assert url == DOCS_URL
        return FetchedContent(requested_url=url, final_url=url, status_code=200, content_type="text/plain",
            body=page_text.encode(), fetched_at=article.fetched_at)

    def response(text):
        return ModelResponse(text=text, usage=ModelUsage(prompt_tokens=100, completion_tokens=35),
            finished_at=article.fetched_at)

    class Model:
        async def stream_complete(self, request, *, cancel, on_delta):
            payload = json.loads(request.prompt)
            excerpts = [item["text"] for item in payload["evidence"]]
            assert any(page_text in text for text in excerpts)
            assert all(PLAN_MODE_SIDE_CLAIM not in text for text in excerpts)
            assert not payload.get("claims")
            return response(ANSWER if supports_primary else "Okunan kaynak araştırma sorusunu yanıtlamıyor.")

        async def complete(self, request, *, cancel):
            payload = json.loads(request.prompt)
            assert request.metadata["flow"] == "evidence_verification"
            assert "answers_all_parts" in request.system
            asked_for_direct_proof.append(payload["question"])
            [source] = [source for source in payload["sources"] if page_text in source["text"]]
            return response(json.dumps({"answers_all_parts": supports_primary, "segments": [{"id": item["id"],
                "supported": supports_primary, "answers_question": supports_primary,
                "evidence": [{"source": source["id"], "quote": DOCS_EXCERPT}] if supports_primary else []}
                for item in payload["segments"]]}))

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    result = asyncio.run(run_deep_research(context, None, model=Model(),
        web_tools=lambda guard: build_web_tools(guard, WebToolSettings(), search_provider=Search())))

    assert [claim.text for claim in result.state["claims"]] == [PLAN_MODE_SIDE_CLAIM]
    assert asked_for_direct_proof == [QUESTION]
    if supports_primary:
        assert result.outcome.status is RunStatus.COMPLETED
        assert ANSWER in result.outcome.report
        assert [citation.url for citation in result.outcome.citations] == [DOCS_URL]
    else:
        assert result.outcome.status is RunStatus.PARTIAL
        assert QUESTION in result.outcome.unresolved_questions
        assert ANSWER not in result.outcome.report
        assert not result.outcome.citations


@pytest.mark.parametrize(("bind_article", "aggregate_complete", "remaining_request"), [
    (True, True, False), (False, True, False), (True, False, False), (True, False, True),
], ids=["article-and-web", "web-only-is-partial", "complete-proof-resolves-aggregate-false", "missing-user-request-remains-partial"])
def test_focused_article_comparison_checks_original_article_and_independent_web_bindings(
    monkeypatch, bind_article, aggregate_complete, remaining_request,
):
    article_text = ("Onion Architecture yaklaşımında Domain ve Application, Infrastructure ayrıntılarından bağımsızdır "
                    "ve bağımlılıklar içe yönelir. Repository arayüzü Application içinde, uygulaması Persistence "
                    "katmanındadır; çalışma zamanında bağımlılık enjeksiyonuyla bağlanır.")
    article = snapshot(article_text).model_copy(update={"title": ".NET Onion Architecture uygulama kılavuzu"})
    official_urls = official_documentation_urls(ONION_QUESTION)
    web_url = official_urls[0]
    web_excerpt = ("Infrastructure implements the repository interfaces declared in the Application layer. "
                   "Dependency injection connects those implementations at runtime.")
    article_answer = ("Makaleye göre bağımlılıklar içe yönelir ve repository arayüzü Application içinde, "
                      "uygulaması Persistence katmanında yer alıp bağımlılık enjeksiyonuyla bağlanır.")
    web_answer = ("Rehbere göre repository arayüzleri Application katmanında ve uygulamaları Infrastructure "
                  "katmanındadır; çalışma zamanında DI ile bağlanır.")
    draft = f"{article_answer} {web_answer}" if bind_article else web_answer
    context = ExecutionContext(run_id="article-web-comparison", conversation_id="research", question=ONION_QUESTION,
        language="tr", article_id=article.article_id, article_revision=article.article_revision,
        article_content_hash=article.content_hash, article_snapshot=article,
        budget_profile=BudgetProfile(name="test", max_web_search_calls=2, max_tool_calls=12,
            max_model_calls=8, max_total_tokens=16000, max_duration_seconds=30))

    class Search:
        async def search(self, query, *, max_results, cancel):
            return [WebSearchResult(url=web_url, title="Architecture documentation", retrieved_at=article.fetched_at)]

    async def fetch(self, url, *, cancel, deadline, url_policy=None):
        assert url in official_urls
        return FetchedContent(requested_url=url, final_url=url, status_code=200, content_type="text/plain",
            body=web_excerpt.encode(), fetched_at=article.fetched_at)

    def response(text):
        return ModelResponse(text=text, usage=ModelUsage(prompt_tokens=100, completion_tokens=35),
            finished_at=article.fetched_at)

    class Model:
        async def stream_complete(self, request, *, cancel, on_delta):
            evidence = json.loads(request.prompt)["evidence"]
            assert any(item["scope"] == "article" and item["text"] == article_text for item in evidence)
            assert any(item["scope"] == "web" and web_excerpt in item["text"] for item in evidence)
            return response(draft)

        async def complete(self, request, *, cancel):
            if request.metadata["flow"] == "article_research":
                return response(draft)
            if request.metadata["flow"] == "research_scope_verification":
                assert article_answer in request.prompt and web_answer in request.prompt
                return response(json.dumps({"unanswered": ["An additional required detail"] if remaining_request else []}))
            assert request.metadata["flow"] == "evidence_verification"
            payload = json.loads(request.prompt)
            article_sources = [source for source in payload["sources"] if source["role"] == "article_claim"]
            assert all(source["text"] in article_text and source["urls"] == [] for source in article_sources)
            article_source = next(source for source in article_sources if source["text"] == article_text)
            [web_source] = [source for source in payload["sources"] if web_url in source["urls"]]
            assert article_source["text"] == article_text and article_source["urls"] == []
            verdicts = []
            for item in payload["segments"]:
                article_binding = item["text"] == article_answer
                quote = article_text if article_binding else web_excerpt
                source = article_source if article_binding else web_source
                verdicts.append({"id": item["id"], "supported": True, "answers_question": True,
                    "evidence": [{"source": source["id"], "quote": quote}]})
            # Even an overconfident verifier cannot mark an article comparison complete without an article binding.
            web_id = verdicts[-1]["id"]
            article_ids = [verdicts[0]["id"]] if bind_article else [web_id]
            return response(json.dumps({"answers_all_parts": aggregate_complete, "segments": verdicts,
                "part_coverage": {"R1": article_ids, "R2": article_ids, "R3": article_ids, "R4": [web_id]}}))

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    result = asyncio.run(run_deep_research(context, None, model=Model(),
        web_tools=lambda guard: build_web_tools(guard, WebToolSettings(), search_provider=Search())))

    assert result.outcome.status is (RunStatus.COMPLETED if bind_article and not remaining_request else RunStatus.PARTIAL)
    assert (article_answer in result.outcome.report) is bind_article
    assert web_answer in result.outcome.report
    assert [citation.url for citation in result.outcome.citations] == [web_url]


@pytest.mark.parametrize(("repair_succeeds", "malformed_proof"), [(True, False), (False, False), (True, True)])
def test_wrong_or_missing_mcp_project_filename_requires_a_grounded_repair(monkeypatch, repair_succeeds, malformed_proof):
    question = ("Claude Code’da proje kapsamındaki MCP sunucusu ayarı ekip arkadaşlarıyla nasıl paylaşılır? "
                "Resmî Claude Code belgelerine dayanarak açıkla.")
    [url] = official_documentation_urls(question)
    quote = "Commit the .mcp.json file in the project root to version control to share the MCP setup with your team."
    wrong = "Proje kökündeki `.claude/settings.json` dosyasını Git deposuna ekleyerek ekiple paylaşın."
    right = "Proje kökündeki `.mcp.json` dosyasını Git deposuna ekleyerek ekiple paylaşın."
    article = snapshot(MODS_BODY)
    context = ExecutionContext(run_id="mcp-required-file", conversation_id="research", question=question,
        language="tr", article_id=article.article_id, article_revision=article.article_revision,
        article_content_hash=article.content_hash, article_snapshot=article,
        budget_profile=BudgetProfile(name="test", max_web_search_calls=2, max_tool_calls=12,
            max_model_calls=8, max_total_tokens=16000, max_duration_seconds=30))
    repairs = []
    required_points = [
        {"text": "Name the exact project-scoped MCP server file `.mcp.json` and locate it in the project root.",
         "role": "source"},
        {"text": "Explain sharing that project file with the team via version control.", "role": "source"},
    ]

    def response(text):
        return ModelResponse(text=text, usage=ModelUsage(prompt_tokens=100, completion_tokens=35),
                             finished_at=article.fetched_at)

    class Search:
        async def search(self, query, *, max_results, cancel):
            return [WebSearchResult(url=url, title="MCP documentation", retrieved_at=article.fetched_at)]

    async def fetch(self, requested, *, cancel, deadline, url_policy=None):
        assert requested == url
        return FetchedContent(requested_url=url, final_url=url, status_code=200, content_type="text/plain",
                              body=quote.encode(), fetched_at=article.fetched_at)

    class Model:
        async def stream_complete(self, request, *, cancel, on_delta):
            assert json.loads(request.prompt)["required_points"] == required_points
            return response(wrong)

        async def complete(self, request, *, cancel):
            if request.metadata["flow"] == "article_research":
                assert json.loads(request.prompt)["required_points"] == required_points
                repairs.append(request)
                return response(right if repair_succeeds else "Dosyayı Git deposuna ekleyip ekiple paylaşın.")
            payload = json.loads(request.prompt)
            [segment] = payload["segments"]
            [source] = payload["sources"]
            segment_id = segment["id"]
            if malformed_proof and not repairs:
                return response('{"segments":[]}')
            return response(json.dumps({"answers_all_parts": True,
                "segments": [{"id": segment_id, "supported": True, "answers_question": True,
                              "evidence": [{"source": source["id"], "quote": quote}]}],
                "part_coverage": {"R1": [segment_id], "R2": [segment_id]}}))

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    result = asyncio.run(run_deep_research(context, None, model=Model(),
        web_tools=lambda guard: build_web_tools(guard, WebToolSettings(), search_provider=Search())))

    assert len(repairs) == 1
    assert wrong not in result.outcome.report
    assert result.outcome.status is (RunStatus.COMPLETED if repair_succeeds else RunStatus.PARTIAL)
    if repair_succeeds:
        assert right in result.outcome.report
        assert [citation.url for citation in result.outcome.citations] == [url]
    else:
        assert any(".mcp.json" in part for part in result.outcome.unresolved_questions)


@pytest.mark.parametrize("qualifying_evidence", [False, True])
def test_conditional_study_question_can_complete_only_with_a_scoped_evidence_gap(monkeypatch, qualifying_evidence):
    question = ("Claude Code Mods’un ekip üretkenliğini yüzde kaç artırdığı bağımsız kontrollü çalışmayla doğrulanabilir mi? "
                "Doğrulama yapılamıyorsa bunu açıkça belirt.")
    url = "https://study.example.org/controlled-productivity"
    quote = "This independent controlled study measured team productivity without testing Claude Code Mods."
    article = snapshot(MODS_BODY)
    context = ExecutionContext(run_id="study-gap", conversation_id="research", question=question, language="tr",
        article_id=article.article_id, article_revision=article.article_revision, article_content_hash=article.content_hash,
        article_snapshot=article, budget_profile=BudgetProfile(name="test", max_web_search_calls=2, max_tool_calls=12,
            max_model_calls=8, max_total_tokens=16000, max_duration_seconds=30))

    def response(text):
        return ModelResponse(text=text, usage=ModelUsage(prompt_tokens=100, completion_tokens=35),
                             finished_at=article.fetched_at)

    class Search:
        async def search(self, query, *, max_results, cancel):
            return [WebSearchResult(url=url, title="Independent study", retrieved_at=article.fetched_at)]

    async def fetch(self, requested, *, cancel, deadline, url_policy=None):
        return FetchedContent(requested_url=requested, final_url=requested, status_code=200, content_type="text/plain",
                              body=quote.encode(), fetched_at=article.fetched_at)

    class Model:
        async def stream_complete(self, request, *, cancel, on_delta):
            return response("Claude Code Mods üretkenliği yüzde 88 artırır.")

        async def complete(self, request, *, cancel):
            if request.metadata["flow"] == "research_evidence_availability":
                assert quote in json.loads(request.prompt)["excerpts"]
                return response(json.dumps({"qualifying_evidence": qualifying_evidence}))
            [segment] = json.loads(request.prompt)["segments"]
            return response(json.dumps({"answers_all_parts": False, "segments": [{"id": segment["id"],
                "supported": False, "answers_question": False, "evidence": []}]}))

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    result = asyncio.run(run_deep_research(context, None, model=Model(),
        web_tools=lambda guard: build_web_tools(guard, WebToolSettings(), search_provider=Search())))

    assert result.outcome.status is (RunStatus.PARTIAL if qualifying_evidence else RunStatus.COMPLETED)
    assert "yüzde 88" not in result.outcome.report
    assert not result.outcome.citations
    if not qualifying_evidence:
        assert "seçilen kaynak bölümlerinde istenen birincil kanıtı doğrulayamadım" in result.outcome.report
        assert not result.outcome.unresolved_questions
