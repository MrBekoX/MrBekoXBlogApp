"""Research search permits and independent source reads have bounded recovery."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from agent_core.budget.guard import BudgetGuard
from agent_core.budget.policy import BudgetPolicy
from agent_core.budget.store import PolicyBudgetStore
from agent_core.errors import AgentErrorCode, PortError
from agent_core.graph.nodes import TaskContext
from agent_core.models import ArticleSnapshot, BudgetProfile, ExecutionContext, compute_content_hash
from agent_core.ports import BudgetKind, WebSearchResult
from agent_core.research.models import ClaimEvidenceRecord, ClaimRecord, ResearchFlowConfig, SourceLedgerEntry, SupportKind
from agent_core.research.nodes import ResearchDeps, _question_sources, make_coverage, make_gather_worker, make_plan
from agent_core.state.artifacts import InMemoryArtifactStore
from agent_core.web import ssrf
from agent_core.web.fetch import HttpFetcher
from agent_core.web.models import FetchedContent
from agent_core.web.settings import WebToolSettings
from agent_core.web.source_policy import official_documentation_urls
from agent_core.web.tools import build_web_tools


NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
QUESTION = "How does the documented queue behavior work?"
MULTI_CLAUSE_QUESTION = (
    "How does Onion Architecture organize dependencies? "
    "Where do EF Core repository interfaces belong, and how does dependency injection connect implementations?"
)


def make_deps(*, searches: int, rounds: int = 2) -> ResearchDeps:
    profile = BudgetProfile(name="small-search", max_web_search_calls=searches, max_tool_calls=12,
        max_model_calls=8, max_total_tokens=16000, max_duration_seconds=60)
    context = ExecutionContext(run_id="bounded-research", conversation_id="queue-guide", question=QUESTION,
        language="en", budget_profile=profile)
    policy = BudgetPolicy.from_budget_profile(profile, max_research_rounds=rounds)
    guard = BudgetGuard(PolicyBudgetStore(policy), policy, context.run_id)
    return ResearchDeps(context=context, route=None, content=None, model=None, tools={}, policy=policy, guard=guard,
        tasks=TaskContext(run_id=context.run_id, guard=guard, artifacts=InMemoryArtifactStore()),
        config=ResearchFlowConfig(max_candidates_per_query=3))


def claims() -> list[ClaimRecord]:
    statements = (
        "A bounded queue blocks producers once it reaches its configured capacity.",
        "The consumer can continue working while the producer waits for a slot.",
        "Cancelling a producer does not clear previously enqueued work.",
    )
    return [ClaimRecord(claim_id=f"claim-{index}", article_id="article", article_revision=1,
        text=statement, char_start=0, char_end=len(statement)) for index, statement in enumerate(statements)]


def comparison_snapshot() -> ArticleSnapshot:
    text = "Onion Architecture directs dependencies toward business policies."
    return ArticleSnapshot(article_id="architecture", article_revision=1, slug="architecture",
        title="Onion Architecture", language="en", content=text, content_hash=compute_content_hash(text), fetched_at=NOW)


@pytest.mark.parametrize("all_documents", [True, False])
def test_article_comparison_reserves_verification_budget_after_acquiring_both_named_documents(all_documents):
    deps = make_deps(searches=2)
    question = ("Bu yazıdaki .NET Onion Architecture yaklaşımında bağımlılık yönünü açıkla. EF Core repository'nin "
                "arayüzü ve uygulaması hangi katmanlarda yer alır? Microsoft'un mimari rehberiyle karşılaştır.")
    context = deps.context.model_copy(update={"question": question})
    snapshot = comparison_snapshot()
    documents = official_documentation_urls(question)
    assert len(documents) == 2
    sources = []
    for index, url in enumerate(documents if all_documents else documents[:1]):
        text = f"Architecture documentation discusses EF Core repository interfaces and dependencies. Edition {index}."
        artifact = deps.tasks.artifacts.put(context.run_id, "source_page", text, created_at=NOW)
        sources.append(SourceLedgerEntry(source_id=f"canonical-{index}", url=url, final_url=url, accessed_at=NOW,
            content_hash=compute_content_hash(text), artifact_id=artifact.artifact_id))

    async def scenario():
        state = {"context": context, "snapshot": snapshot, "sources": sources}
        plan = await make_plan(deps)(state)
        permit = await deps.guard.reserve(BudgetKind.WEB_SEARCH_CALL)
        await deps.guard.commit(permit, 1)
        result = await make_coverage(deps)({**state, **plan})
        assert bool(result["next_gather"]) is not all_documents
        assert (await deps.guard.usage()).committed[BudgetKind.RESEARCH_ROUND] == (1 if all_documents else 2)

    asyncio.run(scenario())


@pytest.mark.parametrize(("limit", "expected_second_wave"), [(2, 1), (4, 3)])
def test_focused_searches_use_remaining_slots_for_distinct_user_clauses_after_lexical_claim_support(limit, expected_second_wave):
    deps = make_deps(searches=limit)
    context = deps.context.model_copy(update={"question": MULTI_CLAUSE_QUESTION})
    snapshot = comparison_snapshot()
    claim = ClaimRecord(claim_id="claim-architecture", article_id=snapshot.article_id,
        article_revision=1, text=snapshot.content, char_start=0, char_end=len(snapshot.content))
    raw_support = ClaimEvidenceRecord(evidence_id="raw-span", claim_id=claim.claim_id, source_id="web-source",
        url="https://docs.example.org/architecture", excerpt=claim.text, char_start=0, char_end=len(claim.text),
        source_content_hash=snapshot.content_hash, support=SupportKind.SUPPORTS, rationale="Raw lexical overlap")

    async def scenario():
        state = {"context": context, "snapshot": snapshot, "claims": [claim]}
        first = await make_plan(deps)(state)
        assert [task["query"] for task in first["next_gather"]] == [MULTI_CLAUSE_QUESTION]
        permit = await deps.guard.reserve(BudgetKind.WEB_SEARCH_CALL)
        await deps.guard.commit(permit, 1)

        second = await make_coverage(deps)({**state, **first, "evidence": [raw_support]})
        tasks = second["next_gather"]
        assert len(tasks) == expected_second_wave
        assert all(task["purpose"] == "sub_question" for task in tasks)
        assert tasks[0]["query"].startswith(MULTI_CLAUSE_QUESTION)
        assert all(task["query"] != claim.text for task in tasks)
        assert len({task["query"] for task in tasks}) == expected_second_wave
        if limit == 4:
            assert tasks[1]["query"].endswith("How does Onion Architecture organize dependencies?")
            assert tasks[2]["query"].endswith("how does dependency injection connect implementations?")

    asyncio.run(scenario())


def test_later_question_clause_outranks_earlier_boilerplate_before_the_passage_limit():
    deps = make_deps(searches=4)
    context = deps.context.model_copy(update={"question": MULTI_CLAUSE_QUESTION})
    official = "https://docs.example.org/z-repository"
    secondary = "https://a.example.net/repository"
    later_clause = "EF Core repository interfaces belong in Application and dependency injection connects implementations."
    candidates = [(f"https://docs.example.org/guide/{index}",
        f"Onion Architecture organizes dependencies across application boundaries. Section {index} of this guide.", 0)
        for index in range(6)]
    candidates.extend([(secondary, later_clause + " The reference example is illustrative.", 2), (official, later_clause, 0)])
    entries = []
    for index, (url, text, rank) in enumerate(candidates):
        ref = deps.tasks.artifacts.put(context.run_id, "source_page", text, created_at=NOW)
        entries.append(SourceLedgerEntry(source_id=f"source-{index}", url=url, final_url=url, accessed_at=NOW,
            content_hash=compute_content_hash(text), extraction_status="ok", full_page_read=True,
            priority_rank=rank, artifact_id=ref.artifact_id))

    passages = _question_sources({"context": context, "snapshot": comparison_snapshot(), "sources": entries}, deps)

    assert 1 <= len(passages) <= 5
    entry, evidence = passages[0]
    assert entry.final_url == official and evidence.urls == (official,)
    assert later_clause in evidence.text


def test_two_search_permits_run_the_primary_question_then_one_targeted_refinement():
    deps = make_deps(searches=2)

    async def scenario():
        state = {"context": deps.context, "claims": claims()}
        first = await make_plan(deps)(state)
        assert [task["query"] for task in first["next_gather"]] == [QUESTION]
        assert first["queries_issued"] == [QUESTION]
        permit = await deps.guard.reserve(BudgetKind.WEB_SEARCH_CALL)
        await deps.guard.commit(permit, 1)

        second = await make_coverage(deps)({**state, **first, "evidence": []})
        [refinement] = second["next_gather"]
        assert refinement["query"] in {claim.text for claim in state["claims"]}
        assert refinement["query"] != QUESTION
        assert refinement["purpose"] == "claim_check"
        assert second["research_round"] == 2
        assert second["queries_issued"] == [refinement["query"]]

    asyncio.run(scenario())


@pytest.mark.parametrize(("searches", "rounds", "scheduled"), [(1, 2, 1), (2, 1, 2)])
def test_first_wave_starts_no_more_than_available_permits(searches, rounds, scheduled):
    deps = make_deps(searches=searches, rounds=rounds)
    first = asyncio.run(make_plan(deps)({"context": deps.context, "claims": claims()}))
    assert len(first["next_gather"]) == scheduled
    assert first["next_gather"][0]["query"] == QUESTION


@pytest.mark.parametrize("held", [False, True], ids=["exhausted", "reserved"])
def test_coverage_does_not_schedule_or_charge_another_round_when_search_permits_are_unavailable(held):
    deps = make_deps(searches=1)

    async def scenario():
        state = {"context": deps.context, "claims": claims()}
        first = await make_plan(deps)(state)
        permit = await deps.guard.reserve(BudgetKind.WEB_SEARCH_CALL)
        if not held:
            await deps.guard.commit(permit, 1)
        second = await make_coverage(deps)({**state, **first, "evidence": []})
        assert second["next_gather"] == []
        assert not second["coverage"].next_round_scheduled
        assert (await deps.guard.usage()).committed[BudgetKind.RESEARCH_ROUND] == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("readable", [True, False], ids=["finds-fallback-pages", "stops-at-result-scan-cap"])
def test_gather_reads_bounded_fallback_results_through_the_existing_budgeted_reader(monkeypatch, readable):
    deps = make_deps(searches=1)
    urls = [f"https://docs.example.org/guide/{index}" for index in range(8)]
    requests: list[int] = []
    fetched: list[str] = []
    page_text = {
        urls[0]: b"A bounded queue blocks producers when the capacity is reached.",
        urls[3]: b"The producer resumes after the consumer releases a waiting slot.",
        urls[4]: b"Cancelling a task leaves earlier enqueued work untouched and ready to consume.",
    } if readable else {}

    class Search:
        async def search(self, query, *, max_results, cancel):
            requests.append(max_results)
            # An overlong provider result still cannot expand the node's scan.
            return [WebSearchResult(url=url, title="Public guide", retrieved_at=NOW) for url in urls]

    async def fetch(self, url, *, cancel, deadline, url_policy=None):
        fetched.append(url)
        if url == urls[1]:
            raise PortError(AgentErrorCode.PROVIDER_ERROR, "Synthetic page exceeds the reader size limit")
        return FetchedContent(requested_url=url, final_url=url, status_code=200, content_type="text/plain",
            body=page_text.get(url, b""), fetched_at=NOW)

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    deps.tools = build_web_tools(deps.guard, WebToolSettings(), search_provider=Search())

    async def scenario():
        gathered = await make_gather_worker(deps)({"query": QUESTION, "round": 1, "purpose": "sub_question",
            "ref_id": "sq:0", "sub_question": QUESTION})
        assert requests == [6]
        assert fetched == urls[:5 if readable else 6]
        assert {entry.final_url for entry in gathered["sources"]} == set(page_text)
        assert all(entry.full_page_read and entry.extraction_status == "ok" for entry in gathered["sources"])
        usage = await deps.guard.usage()
        assert usage.committed[BudgetKind.SOURCE_PAGE_READ] == len(fetched)
        assert usage.committed[BudgetKind.WEB_SEARCH_CALL] == 1
        assert any(error.code == AgentErrorCode.PROVIDER_ERROR.value for error in gathered["errors"])

    asyncio.run(scenario())


def test_official_locator_can_supply_an_omitted_topic_and_filter_the_final_source(monkeypatch):
    question = "How does Claude Code share a project-scoped MCP server? Use official Claude Code documentation."
    mcp = "https://code.claude.com/docs/en/mcp"
    settings = "https://code.claude.com/docs/en/settings"
    api_docs = "https://platform.claude.com/docs/en/agents-and-tools/mcp-connector"
    mirror = "https://docs.example.org/reference"
    deps = make_deps(searches=1)
    deps.context = deps.context.model_copy(update={"question": question})
    fetched: list[str] = []

    class Search:
        async def search(self, query, *, max_results, cancel):
            return [WebSearchResult(url=url, title="Search result", retrieved_at=NOW) for url in (api_docs, settings)]

    async def fetch(self, url, *, cancel, deadline, url_policy=None):
        fetched.append(url)
        text = (b"Place the project-scoped MCP configuration in .mcp.json and share it with your team."
                if url == mcp else b"This mirror describes a general configuration file.")
        return FetchedContent(requested_url=url, final_url=mirror if url == settings else url,
            status_code=200, content_type="text/plain", body=text, fetched_at=NOW)

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    deps.tools = build_web_tools(deps.guard, WebToolSettings(), search_provider=Search())

    async def scenario():
        gathered = await make_gather_worker(deps)({"query": question, "round": 1, "purpose": "sub_question",
            "ref_id": "sq:0", "sub_question": question})

        assert fetched == [mcp, settings]
        [source] = gathered["sources"]
        assert source.final_url == mcp and source.full_page_read
        assert ".mcp.json" in deps.tasks.artifacts.get(deps.context.run_id, source.artifact_id)
        usage = await deps.guard.usage()
        assert usage.committed[BudgetKind.WEB_SEARCH_CALL] == 1
        assert usage.committed[BudgetKind.SOURCE_PAGE_READ] == 2

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("location", "admitted_final_url"),
    [
        ("https://docs.example.org/reference", None),
        ("/docs/en/settings-reference", "https://code.claude.com/docs/en/settings-reference"),
    ],
    ids=["outside-authority", "within-authority"],
)
def test_official_research_checks_redirect_scope_before_resolving(monkeypatch, location, admitted_final_url):
    question = "What settings does Claude Code support? Use official Claude Code documentation."
    candidate = "https://code.claude.com/docs/en/settings"
    deps = make_deps(searches=1)
    deps.context = deps.context.model_copy(update={"question": question})
    resolved_hosts: list[str] = []
    requested_urls: list[str] = []

    class Search:
        async def search(self, query, *, max_results, cancel):
            return [WebSearchResult(url=candidate, title="Settings guide", retrieved_at=NOW)]

    async def resolve(host):
        resolved_hosts.append(host)
        return ["93.184.216.34"]

    async def request(self, target, ip, *, cancel, extra_headers):
        requested_urls.append(target.url)
        if target.url == candidate:
            return 302, {"location": location}, b""
        return 200, {"content-type": "text/plain"}, b"Fixture settings reference describes configuration options."

    monkeypatch.setattr(ssrf, "_system_resolver", resolve)
    monkeypatch.setattr(HttpFetcher, "_request_once", request)
    deps.tools = build_web_tools(deps.guard, WebToolSettings(), search_provider=Search())

    gathered = asyncio.run(make_gather_worker(deps)({"query": question, "round": 1, "purpose": "sub_question",
        "ref_id": "sq:1", "sub_question": question}))

    if admitted_final_url is None:
        assert resolved_hosts == ["code.claude.com"]
        assert requested_urls == [candidate]
        assert not gathered["sources"]
    else:
        assert resolved_hosts == ["code.claude.com", "code.claude.com"]
        assert requested_urls == [candidate, admitted_final_url]
        assert [source.final_url for source in gathered["sources"]] == [admitted_final_url]
