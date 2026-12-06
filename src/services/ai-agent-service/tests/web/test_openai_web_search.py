"""Offline tests for the OpenAI Responses search tool and the worker's research binding."""

import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from agent_core.budget.guard import BudgetGuard
from agent_core.budget.policy import BudgetPolicy
from agent_core.budget.store import PolicyBudgetStore
from agent_core.errors import AgentErrorCode, PortError
from agent_core.models import BudgetProfile, ExecutionContext
from agent_core.ports import BudgetKind
from agent_core.research.models import ResearchReport
from agent_core.research.nodes import make_finalize
from agent_core.research.runner import run_deep_research
from agent_core.web.config import research_tools_from_env
from agent_core.web.fetch import HttpFetcher
from agent_core.web.models import FetchedContent


ENV = {"AGENT_WEB_SEARCH_PROVIDER": "openai", "AGENT_LLM_API_KEY": "test-only-key"}


def guard_for_test(**limits):
    policy = BudgetPolicy(**limits)
    return BudgetGuard(PolicyBudgetStore(policy), policy, "native-web-search-regression")


def mock_client(monkeypatch, handler):
    constructor = httpx.AsyncClient

    def client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return constructor(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)


def native_output():
    return {
        "status": "completed",
        "usage": {"input_tokens": 350, "output_tokens": 35},
        "tool_usage": {"web_search": {"num_requests": 1}},
        "output": [
            {"type": "web_search_call", "status": "completed", "action": {"type": "search", "sources": [
                {"type": "url", "url": "https://example.com/further-reading"},
                {"type": "url", "url": "https://example.org/primary"},
                {"type": "url", "url": "https://example.net/other"},
            ]}},
            {"type": "message", "role": "assistant", "content": [{"type": "output_text",
                "text": "Generated prose links to https://unverified.example/fake.",
                "annotations": [{"type": "url_citation", "url": "https://example.org/primary", "title": "Primary"}]}]},
        ],
    }


def test_production_search_binding_uses_only_structured_urls_and_charges_both_budgets(monkeypatch):
    received = []

    def respond(request):
        received.append(request)
        assert request.method == "POST"
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.headers["Authorization"] == "Bearer test-only-key"
        body = json.loads(request.content)
        assert body["model"] == "gpt-6-luna"
        assert body["input"] == "public documentation query"
        assert body["tools"] == [{"type": "web_search", "search_context_size": "low", "external_web_access": True}]
        assert body["tool_choice"] == "required"
        assert body["include"] == ["web_search_call.action.sources"]
        assert body["max_tool_calls"] == 1
        assert body["max_output_tokens"] == 256
        assert body["store"] is False
        return httpx.Response(200, json=native_output())

    mock_client(monkeypatch, respond)
    guard = guard_for_test(max_search_calls=1, max_model_calls=2)
    factory = research_tools_from_env({**ENV, "AGENT_LLM_BASE_URL": " https://api.openai.com/v1/ "})
    assert callable(factory)
    tools = factory(guard)

    async def scenario():
        results = await tools["search_web"].search("public documentation query", max_results=2)
        assert [result.url for result in results] == ["https://example.org/primary", "https://example.com/further-reading"]
        assert all(result.snippet is None for result in results)
        usage = (await guard.usage()).committed
        assert usage[BudgetKind.WEB_SEARCH_CALL] == usage[BudgetKind.MODEL_CALL] == 1
        assert usage[BudgetKind.TOKEN] == 385
        assert "read_source" in tools and "source_reader" in tools
        with pytest.raises(PortError) as blocked:
            await tools["search_web"].search("blocked by search limit")
        assert blocked.value.code is AgentErrorCode.BUDGET_EXHAUSTED

    asyncio.run(scenario())
    assert len(received) == 1


def test_native_search_keeps_official_product_documentation_and_ranks_the_requested_topic(monkeypatch):
    mcp = "https://code.claude.com/docs/en/mcp"
    settings = "https://code.claude.com/docs/en/settings"
    api_docs = "https://platform.claude.com/docs/en/agents-and-tools/mcp-connector"
    query = "Claude Code’da proje kapsamındaki MCP sunucusu ayarı nasıl paylaşılır? Resmî Claude Code belgelerine dayan."
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        payload = native_output()
        payload["output"][0]["action"]["sources"] = [{"type": "url", "url": url} for url in (settings, mcp)]
        payload["output"][1]["content"][0]["annotations"] = [{"type": "url_citation", "url": api_docs, "title": "API docs"}]
        return httpx.Response(200, json=payload)

    mock_client(monkeypatch, respond)
    tool = research_tools_from_env(ENV)(guard_for_test())["search_web"]
    results = asyncio.run(tool.search(query, max_results=2))

    assert sent[0]["tools"][0]["filters"] == {"allowed_domains": ["code.claude.com"]}
    assert [result.url for result in results] == [mcp, settings]


@pytest.mark.parametrize("environment", [
    {"AGENT_WEB_SEARCH_PROVIDER": "openai"},
    {**ENV, "AGENT_WEB_SEARCH_URL": "https://custom.example/"},
    {**ENV, "AGENT_WEB_SEARCH_API_KEY": "wrong-secret"},
    {**ENV, "AGENT_LLM_BASE_URL": "https://custom.example/v1"},
    {**ENV, "AGENT_WEB_SEARCH_PROVIDER": "unexpected-provider"},
])
def test_invalid_native_search_configuration_is_reported_without_values(environment):
    with pytest.raises(PortError) as error:
        research_tools_from_env(environment)
    assert error.value.code is AgentErrorCode.CONFIG_ERROR
    for redacted in ("test-only-key", "wrong-secret", "unexpected-provider", "https://custom.example/"):
        assert redacted not in str(error.value)


@pytest.mark.parametrize("status", [307, 429, 503])
def test_search_never_follows_redirects_or_retries_provider_errors(monkeypatch, status):
    received = []

    def respond(request):
        received.append(request)
        return httpx.Response(status, headers={"Location": "https://other.example/"},
            json={"error": "test-only-key and untrusted upstream detail"})

    mock_client(monkeypatch, respond)
    guard = guard_for_test(max_attempts_per_action=3)
    tool = research_tools_from_env(ENV)(guard)["search_web"]
    with pytest.raises(PortError) as error:
        asyncio.run(tool.search("ordinary search"))
    assert error.value.code is AgentErrorCode.PROVIDER_ERROR
    assert not error.value.retryable
    assert "test-only-key" not in str(error.value)
    assert "upstream detail" not in str(error.value)
    assert len(received) == 1


def test_successful_research_journals_search_model_tokens_and_reads_evidence_separately(monkeypatch):
    mock_client(monkeypatch, lambda request: httpx.Response(200, json=native_output()))
    context = ExecutionContext(run_id="report-usage", conversation_id="research", question="Research queue sizing",
        language="en", budget_profile=BudgetProfile(name="test", max_web_search_calls=2, max_tool_calls=4,
            max_duration_seconds=30, max_model_calls=2, max_total_tokens=8000))
    text = "The fetched documentation independently describes bounded queues."

    async def fetch(self, url, *, cancel, deadline, url_policy=None):
        # The reader's call has no authorization headers from the search port.
        assert url == "https://example.org/primary"
        return FetchedContent(requested_url=url, final_url=url, status_code=200, content_type="text/plain",
            body=text.encode(), fetched_at=datetime.now(timezone.utc))

    def build_graph(deps):
        class Graph:
            async def ainvoke(self, initial):
                local_events = []
                candidates = await deps.tools["search_web"].search("queue sizing", max_results=1, events_sink=local_events)
                page = await deps.tools["read_source"].read(candidates[0].url, events_sink=local_events)
                assert page.text == text
                report = ResearchReport(report_id="report", run_id=context.run_id, question=context.question,
                    scope="Public documentation", article_relation="Independent sources", generated_at=datetime.now(timezone.utc),
                    summary=text, text=text, sources=[page.to_source_reference()], completeness="complete",
                    completeness_note="Verified public documentation")
                return await make_finalize(deps)({**initial, "report": report, "usage_events": local_events})

        return Graph()

    monkeypatch.setattr(HttpFetcher, "fetch", fetch)
    monkeypatch.setattr("agent_core.research.runner.build_deep_research_graph", build_graph)
    result = asyncio.run(run_deep_research(context, None, model=None, web_tools=research_tools_from_env(ENV)))
    assert result.outcome.status.value == "completed"
    assert result.outcome.usage.web_search_calls == 1
    assert result.outcome.usage.model_calls == 1
    assert result.outcome.usage.total_tokens == 385
    assert len(result.outcome.citations) == 1


def test_search_rejects_exhausted_token_budget_before_sending(monkeypatch):
    def forbidden(request):
        pytest.fail("No hosted call is permitted with an exhausted model token budget")

    mock_client(monkeypatch, forbidden)
    guard = guard_for_test(max_total_tokens=256)
    tool = research_tools_from_env(ENV)(guard)["search_web"]

    async def scenario():
        with pytest.raises(PortError) as error:
            await tool.search("ordinary search")
        assert error.value.code is AgentErrorCode.BUDGET_EXHAUSTED
        usage = (await guard.usage()).committed
        assert all(usage.get(kind, 0) == 0 for kind in (BudgetKind.WEB_SEARCH_CALL, BudgetKind.MODEL_CALL, BudgetKind.TOKEN))

    asyncio.run(scenario())


@pytest.mark.parametrize(("tokens", "expected"), [(9000, 2), (2500, 4)])
def test_hosted_search_admission_leaves_answer_room_after_measured_usage(monkeypatch, tokens, expected):
    async def scenario():
        dispatched = 0

        async def respond(request):
            nonlocal dispatched
            dispatched += 1
            await asyncio.sleep(0)
            return httpx.Response(200, json={**native_output(),
                "usage": {"input_tokens": tokens - 35, "output_tokens": 35}})

        mock_client(monkeypatch, respond)
        guard = guard_for_test(max_search_calls=4, max_total_tokens=32000)
        search = research_tools_from_env(ENV)(guard)["search_web"]
        await search.search("main research question")
        followups = await asyncio.gather(*(search.search(f"evidence topic {index}") for index in range(3)),
                                         return_exceptions=True)
        rejected = [item for item in followups if isinstance(item, PortError)]
        assert all(error.code is AgentErrorCode.BUDGET_EXHAUSTED for error in rejected)
        assert dispatched == expected
        assert len(rejected) == 4 - expected
        assert (await guard.usage()).committed[BudgetKind.TOKEN] == tokens * expected

    asyncio.run(scenario())


def test_search_cancellation_closes_in_flight_request_and_preserves_uncertain_usage(monkeypatch):
    async def scenario():
        started = asyncio.Event()
        closed = asyncio.Event()
        cancelled = asyncio.Event()

        class Cancel:
            def is_cancelled(self):
                return cancelled.is_set()

            def raise_if_cancelled(self):
                if self.is_cancelled():
                    raise PortError(AgentErrorCode.CANCELLED, "Local cancellation")

        async def respond(request):
            started.set()
            try:
                await asyncio.Future()
            finally:
                closed.set()

        mock_client(monkeypatch, respond)
        guard = guard_for_test()
        tool = research_tools_from_env(ENV)(guard)["search_web"]
        async with asyncio.timeout(2):
            task = asyncio.create_task(tool.search("ordinary search", cancel=Cancel()))
            await started.wait()
            cancelled.set()
            with pytest.raises(PortError) as error:
                await task
        assert error.value.code is AgentErrorCode.CANCELLED
        assert closed.is_set()
        assert len(guard.recorded_events) == 2 and all(event.uncertain for event in guard.recorded_events)

    asyncio.run(scenario())


@pytest.mark.parametrize("case", ["oversized", "no-search", "extra-search"])
def test_search_rejects_unusable_responses_without_using_any_generated_text(monkeypatch, case):
    def respond(request):
        if case == "oversized":
            return httpx.Response(200, content=b"a" * (256 * 1024 + 1))
        payload = native_output()
        if case == "no-search":
            payload["output"].pop(0)
        else:
            payload["tool_usage"]["web_search"]["num_requests"] = 2
        return httpx.Response(200, json=payload)

    mock_client(monkeypatch, respond)
    tool = research_tools_from_env(ENV)(guard_for_test())["search_web"]
    with pytest.raises(PortError) as error:
        asyncio.run(tool.search("ordinary search"))
    assert error.value.code is AgentErrorCode.PROVIDER_ERROR
    assert error.value.usage_uncertain and not error.value.retryable
    assert "unverified.example" not in str(error.value)


def test_search_can_use_completed_sources_if_generated_output_reaches_token_cap(monkeypatch):
    payload = native_output()
    payload["status"] = "incomplete"
    payload["incomplete_details"] = {"reason": "max_output_tokens"}
    payload["output"].pop()  # the prose and its citations were never produced
    sources = payload["output"][0]["action"]["sources"]
    sources.insert(0, {"type": "url", "url": "ftp://example.info/readme"})
    mock_client(monkeypatch, lambda request: httpx.Response(200, json=payload))
    tool = research_tools_from_env(ENV)(guard_for_test())["search_web"]
    results = asyncio.run(tool.search("ordinary search", max_results=1))
    assert [result.url for result in results] == ["https://example.com/further-reading"]
