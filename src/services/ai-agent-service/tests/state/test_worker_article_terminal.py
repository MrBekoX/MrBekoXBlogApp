"""Article abstentions remain successful through the worker terminal write."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from agent_core.analysis.runner import run_article_analysis
from agent_core.content.index import IndexResult
from agent_core.content.models import IndexedChunk
from agent_core.models import AgentMode, ArticleChunk, RunIntent
from agent_core.ports import ModelResponse, ModelUsage
from agent_core.qa.runner import run_article_qa
from conftest import make_context, make_route, make_snapshot
from messaging.job_store import ClaimedJob, TerminalWriteResult
from messaging.worker import ExecutionDependencies, ExecutionWorker, WorkerSettings, _MeteredModel
from worker.helpers import make_envelope_for, make_execution_payload


@pytest.mark.parametrize("wire_version", [1, 2])
@pytest.mark.parametrize(("run_article", "mode", "intent"), [
    (run_article_qa, AgentMode.FAST, RunIntent.ARTICLE_QA),
    (run_article_analysis, AgentMode.ANALYSIS, RunIntent.EXPLAIN),
], ids=["fast", "analysis"])
def test_worker_publishes_uncited_article_abstention_as_completed(wire_version, run_article, mode, intent):
    async def scenario():
        now = datetime.now(timezone.utc)
        snapshot = make_snapshot(
            article_id=str(uuid4()), title="Claude Code Mods",
            content="Claude Mods, Claude Code'da özel komutlar ve bilgi panelleri sağlar.",
        )
        record = IndexedChunk(
            chunk=ArticleChunk(
                article_id=snapshot.article_id, article_revision=snapshot.article_revision,
                chunk_index=0, content=snapshot.content, char_start=0, char_end=len(snapshot.content),
            ),
            content_hash=snapshot.content_hash, heading_path=[snapshot.title], anchor="claude-mods", language="tr",
        )
        context = make_context(
            run_id=str(uuid4()), conversation_id=str(uuid4()), article_snapshot=snapshot,
            question='Makalede anlatılan "Claude Mods" özelliğini bilimsel araştırmalarımda nasıl kullanırım?',
            conversation_topic="auto" if wire_version == 2 else None,
        )
        route = make_route(run_id=context.run_id, selected_mode=mode, intent=intent)
        draft = snapshot.content
        verification_requests = []

        class Model:
            async def stream_complete(self, request, *, cancel, on_delta):
                await on_delta(draft)
                return ModelResponse(text=draft, usage=ModelUsage(prompt_tokens=20, completion_tokens=10),
                                     finished_at=now)

            async def complete(self, request, *, cancel):
                verification_requests.append(request)
                segments = json.loads(request.prompt)["segments"]
                verdicts = [{"id": segment["id"], "supported": True, "answers_question": False,
                             "evidence": [{"source": "S1", "quote": snapshot.content}]} for segment in segments]
                return ModelResponse(text=json.dumps({"segments": verdicts}),
                                     usage=ModelUsage(prompt_tokens=20, completion_tokens=10), finished_at=now)

        class Retriever:
            async def ensure_indexed(self, *args, **kwargs):
                return IndexResult(snapshot.article_id, snapshot.article_revision, 1, False)

            async def retrieve(self, *args, **kwargs):
                return [record]

        writes = []

        class TerminalStore:
            async def complete_job(self, run_id, result, fencing_token, *, outbox_event):
                writes.append((result, outbox_event))
                return TerminalWriteResult(outcome="completed")

            async def fail_job(self, run_id, result, fencing_token, *, outbox_event):
                writes.append((result, outbox_event))
                return TerminalWriteResult(outcome="failed")

        deadline = now + timedelta(seconds=30)
        payload = make_execution_payload(context.question, mode_preference=mode.value)
        envelope = make_envelope_for(context.run_id, context.conversation_id, str(uuid4()), payload,
                                     deadline_at=deadline, schema_version=wire_version)
        claimed = ClaimedJob(
            job_id=uuid4(), run_id=context.run_id, conversation_id=context.conversation_id,
            origin_message_id=envelope.message_id, payload=payload, envelope=envelope,
            queue_class="fast", deadline_at=deadline, execution_attempt=1, fencing_token=7,
            accepted_at=now, started_at=now, wire_version=wire_version,
        )
        model = Model()
        metered = _MeteredModel(model)
        worker = ExecutionWorker(TerminalStore(), ExecutionDependencies(model=model),
                                 settings=WorkerSettings(worker_id="article-terminal-test"))
        graph_result = await run_article(context, route, model=metered, retriever=Retriever())
        assert len(verification_requests) == 1

        terminal = await worker._finish_outcome(claimed, outcome=graph_result.outcome, metered=metered,
                                                context=context, run_intent=intent)

        [(recorded, event)] = writes
        assert terminal.action == "completed", recorded
        assert recorded["outcome"] == "completed"
        assert event.message_type == "agent.run.completed"
        assert event.schema_version == wire_version
        assert event.payload["selected_mode"] == mode.value
        assert event.payload["source_scope"] == "general"
        assert event.payload["answer"].startswith("Bu soruya makaledeki kanıtlarla doğrulanmış bir yanıt veremiyorum.")
        assert draft not in event.payload["answer"]
        assert event.payload["citations"] == []
        assert event.payload.get("run_intent") == (intent.value if wire_version == 2 else None)

    asyncio.run(scenario())
