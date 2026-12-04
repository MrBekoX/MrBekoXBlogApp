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
from agent_core.models import BudgetProfile, ExecutionContext
from agent_core.ports import BudgetKind, WebSearchResult
from agent_core.research.models import ClaimRecord, ResearchFlowConfig
from agent_core.research.nodes import ResearchDeps, make_coverage, make_gather_worker, make_plan
from agent_core.state.artifacts import InMemoryArtifactStore
from agent_core.web.fetch import HttpFetcher
from agent_core.web.models import FetchedContent
from agent_core.web.settings import WebToolSettings
from agent_core.web.tools import build_web_tools


NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
QUESTION = "How does the documented queue behavior work?"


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

    async def fetch(self, url, *, cancel, deadline):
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
