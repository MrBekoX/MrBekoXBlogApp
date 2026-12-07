"""The persisted job deadline bounds fresh and resumed workflows."""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from agent_core.checkpoint.models import CheckpointKind
from agent_core.checkpoint.resume import save_checkpoint
from agent_core.entrypoints import PreparedRun
from agent_core.errors import AgentErrorCode, PortError
from agent_core.models import AgentOutcome, RunStatus, SourceScope, UsageRecord
from conftest import make_context, make_route, make_usage
from messaging.job_store import ClaimedJob, TerminalWriteResult
from messaging.worker import ExecutionDependencies, ExecutionWorker, WorkerSettings, stable_execution_id
from worker.helpers import make_envelope_for, make_execution_payload


class RecordingStore:
    def __init__(self):
        self.writes = []

    async def has_cancel_intent(self, run_id):
        return False

    async def renew_lease(self, run_id, fencing_token, lease_seconds):
        return True

    async def release_job_lease(self, run_id, fencing_token):
        return True

    async def fail_job(self, run_id, result, fencing_token, *, outbox_event):
        self.writes.append((result, outbox_event))
        return TerminalWriteResult(outcome="failed")

    async def complete_job(self, run_id, result, fencing_token, *, outbox_event):
        self.writes.append((result, outbox_event))
        return TerminalWriteResult(outcome="completed")


class FixtureCheckpoints:
    def __init__(self):
        self.latest = None

    async def save(self, run_id, checkpoint_id, payload):
        self.latest = checkpoint_id, payload

    async def load_latest(self, run_id):
        if self.latest is None:
            raise PortError(AgentErrorCode.NOT_FOUND, "No fixture checkpoint")
        return self.latest


def make_claimed(*, recovered, deadline_after=0.5, article=None):
    started_at = datetime.now(timezone.utc)
    deadline_at = started_at + timedelta(seconds=deadline_after)
    payload = make_execution_payload()
    if article is not None:
        payload.update(article)
    envelope = make_envelope_for(
        str(uuid4()), str(uuid4()), str(uuid4()), payload, deadline_at=deadline_at,
    )
    return ClaimedJob(
        job_id=uuid4(), run_id=envelope.run_id, conversation_id=envelope.conversation_id,
        origin_message_id=envelope.message_id, payload=payload, envelope=envelope,
        queue_class="fast", deadline_at=deadline_at, execution_attempt=2 if recovered else 1,
        fencing_token=7, accepted_at=started_at, started_at=started_at, recovered=recovered,
    )


@pytest.mark.parametrize("recovered", [False, True], ids=["unbound-command", "old-general-plan"])
def test_article_only_worker_rejects_unbound_commands_and_nonarticle_checkpoints(recovered):
    async def scenario():
        store = RecordingStore()
        checkpoints = FixtureCheckpoints()
        worker = ExecutionWorker(
            store, ExecutionDependencies(model=object(), retriever=object(), article_only=True),
            settings=WorkerSettings(worker_id="article-only-test"), checkpoint_store=checkpoints,
        )
        article = {"article_id": str(uuid4()), "article_revision": 1, "article_content_hash": "0" * 64}
        claimed = make_claimed(recovered=recovered, deadline_after=20, article=article if recovered else None)
        if recovered:
            execution_id = stable_execution_id(claimed.run_id)
            prepared = PreparedRun(
                context=make_context(run_id=claimed.run_id, conversation_id=claimed.conversation_id, **article),
                route=make_route(run_id=claimed.run_id, source_scope=SourceScope.GENERAL),
                prepared_at=claimed.started_at, execution_id=execution_id,
            )
            await save_checkpoint(
                checkpoints, run_id=claimed.run_id, execution_id=execution_id,
                kind=CheckpointKind.PREPARED, payload=prepared.model_dump_json().encode(),
            )

        result = await worker.execute_claimed(claimed)

        assert result.action == "failed"
        [(record, event)] = store.writes
        assert record["error_code"] == "validation_error"
        assert event.message_type == "agent.run.failed"
        assert event.payload["error_code"] == "validation_error"

    asyncio.run(scenario())


@pytest.mark.parametrize("recovered", [False, True], ids=["new-job", "legacy-article-checkpoint"])
def test_out_of_scope_question_returns_canned_answer_before_mode_selection(monkeypatch, recovered):
    async def scenario():
        store = RecordingStore()
        checkpoints = FixtureCheckpoints()
        worker = ExecutionWorker(
            store, ExecutionDependencies(model=object(), retriever=object(), article_only=True),
            settings=WorkerSettings(worker_id="article-only-test"), checkpoint_store=checkpoints,
        )
        article = {"article_id": str(uuid4()), "article_revision": 1, "article_content_hash": "0" * 64}
        claimed = make_claimed(recovered=recovered, deadline_after=20, article=article)
        if recovered:
            execution_id = stable_execution_id(claimed.run_id)
            prepared = PreparedRun(
                context=make_context(run_id=claimed.run_id, conversation_id=claimed.conversation_id,
                                     question=claimed.payload["question"], **article),
                route=make_route(run_id=claimed.run_id, source_scope=SourceScope.ARTICLE),
                prepared_at=claimed.started_at, execution_id=execution_id,
            )
            await save_checkpoint(
                checkpoints, run_id=claimed.run_id, execution_id=execution_id,
                kind=CheckpointKind.PREPARED, payload=prepared.model_dump_json().encode(),
            )

        async def unrelated(context, **kwargs):
            assert context.article_id == article["article_id"]
            return False, UsageRecord(run_id=context.run_id, model_calls=1, recorded_at=claimed.started_at)

        async def unexpected_route(*args, **kwargs):
            pytest.fail("The worker must stop before choosing or running an article mode.")

        monkeypatch.setattr("messaging.worker.check_article_question", unrelated, raising=False)
        monkeypatch.setattr("messaging.worker.prepare_and_route", unexpected_route)
        monkeypatch.setattr("messaging.worker.resume", unexpected_route)

        result = await worker.execute_claimed(claimed)

        assert result.action == "completed"
        [(_, event)] = store.writes
        assert event.message_type == "agent.run.completed"
        assert event.payload["answer"] == "Sadece bu makale bağlamındaki sorulara cevap verebilirim."
        assert event.payload["citations"] == []

    asyncio.run(scenario())


@pytest.mark.parametrize("stage", ["route", "fresh", "checkpoint", "resume"])
def test_claimed_worker_stops_in_flight_work_at_original_deadline(monkeypatch, stage):
    async def scenario():
        store = RecordingStore()
        checkpoints = FixtureCheckpoints()
        worker = ExecutionWorker(
            store, ExecutionDependencies(model=object()),
            settings=WorkerSettings(worker_id="deadline-test"),
            checkpoint_store=checkpoints,
        )
        claimed = make_claimed(recovered=stage in {"checkpoint", "resume"})
        started = False
        interrupted = False

        async def stall(*args, **kwargs):
            nonlocal started, interrupted
            started = True
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                interrupted = True
                if stage != "resume":
                    raise
                # A graph runner can convert task cancellation into an outcome.
                return AgentOutcome(
                    selected_mode=make_route().selected_mode,
                    status=RunStatus.CANCELLED,
                    source_scope=SourceScope.ARTICLE,
                    usage=make_usage(run_id=claimed.run_id),
                )

        monkeypatch.setattr(worker, "_execute_prepared", stall)
        if stage == "route":
            monkeypatch.setattr("messaging.worker.prepare_and_route", stall)
        if stage == "checkpoint":
            monkeypatch.setattr("messaging.worker.load_resume_payload", stall)
        if stage == "resume":
            execution_id = stable_execution_id(claimed.run_id)
            prepared = PreparedRun(
                context=make_context(run_id=claimed.run_id, conversation_id=claimed.conversation_id),
                route=make_route(run_id=claimed.run_id),
                prepared_at=claimed.started_at,
                execution_id=execution_id,
            )
            await save_checkpoint(
                checkpoints, run_id=claimed.run_id, execution_id=execution_id,
                kind=CheckpointKind.PREPARED, payload=prepared.model_dump_json().encode(),
            )
            monkeypatch.setattr("messaging.worker.resume", stall)

        async with asyncio.timeout(2):
            result = await worker.execute_claimed(claimed)

        assert started, result.detail
        assert interrupted
        assert result.action == "failed"
        [(record, event)] = store.writes
        assert record["error_code"] == "timeout"
        assert event.message_type == "agent.run.failed"
        assert event.payload["error_code"] == "timeout"
        assert event.payload["fencing_token"] == str(claimed.fencing_token)

    asyncio.run(scenario())


@pytest.mark.parametrize(("stage", "lease_lost"), [
    ("routing", False), ("generation", False), ("generation", True),
], ids=["routing", "generation", "lease-loss-wins"])
def test_claimed_worker_observes_a_cancel_recorded_after_work_started(monkeypatch, stage, lease_lost):
    async def scenario():
        started = asyncio.Event()
        observed = asyncio.Event()
        requested = asyncio.Event()
        finalizations = []

        class CancelIntentStore(RecordingStore):
            async def has_cancel_intent(self, run_id):
                return requested.is_set()

            async def renew_lease(self, run_id, fencing_token, lease_seconds):
                return not (lease_lost and requested.is_set())

        class RecordingControl:
            async def mark_cancelled_if_running(self, run_id, **kwargs):
                assert requested.is_set()
                finalizations.append(run_id)
                return "cancelled"

        async def wait_for_cancellation(cancel):
            started.set()
            try:
                while True:
                    cancel.raise_if_cancelled()
                    await asyncio.sleep(0.005)
            except PortError as error:
                if error.code is AgentErrorCode.CANCELLED:
                    observed.set()
                raise

        class BlockingModel:
            async def stream_complete(self, request, *, cancel, on_delta):
                await wait_for_cancellation(cancel)

        if stage == "routing":
            async def block_routing(context, *, cancel, **kwargs):
                await wait_for_cancellation(cancel)

            monkeypatch.setattr("messaging.worker.prepare_and_route", block_routing)

        store = CancelIntentStore()
        worker = ExecutionWorker(
            store, ExecutionDependencies(model=BlockingModel()),
            settings=WorkerSettings(worker_id="cancellation-test", renew_interval_seconds=0.01),
            checkpoint_store=FixtureCheckpoints(), control_store=RecordingControl(),
        )
        claimed = make_claimed(recovered=False, deadline_after=10)
        task = asyncio.create_task(worker.execute_claimed(claimed))
        try:
            async with asyncio.timeout(1):
                await started.wait()
                requested.set()
                result = await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        assert observed.is_set(), "The in-flight operation did not receive the worker's cancellation signal"
        assert result.action == ("aborted_lease_lost" if lease_lost else "aborted_cancel")
        assert finalizations == ([] if lease_lost else [claimed.run_id])
        assert store.writes == []

    asyncio.run(scenario())


def test_checkpoint_storage_timeout_can_still_recover_before_the_job_deadline(monkeypatch):
    async def storage_timeout(*args, **kwargs):
        raise PortError(AgentErrorCode.TIMEOUT, "Temporary checkpoint read timeout", retryable=True)

    monkeypatch.setattr("messaging.worker.load_resume_payload", storage_timeout)
    store = RecordingStore()
    worker = ExecutionWorker(
        store, ExecutionDependencies(model=object()), settings=WorkerSettings(worker_id="recovery-test"),
        checkpoint_store=FixtureCheckpoints(),
    )

    result = asyncio.run(worker.execute_claimed(make_claimed(recovered=True, deadline_after=10)))

    assert result.action == "error_transient"
    assert store.writes == []


@pytest.mark.parametrize("payload", [b'{"context":', b'{"context":{}}', b"\xff"],
                         ids=["truncated-json", "invalid-schema", "invalid-utf8"])
def test_invalid_checkpoint_body_fails_safely_without_starting_a_model(monkeypatch, payload):
    async def legacy_checkpoint(*args, **kwargs):
        return None, payload

    monkeypatch.setattr("messaging.worker.load_resume_payload", legacy_checkpoint)
    store = RecordingStore()
    worker = ExecutionWorker(
        store, ExecutionDependencies(model=object()), settings=WorkerSettings(worker_id="checkpoint-test"),
        checkpoint_store=FixtureCheckpoints(),
    )

    result = asyncio.run(worker.execute_claimed(make_claimed(recovered=True, deadline_after=10)))

    assert result.action == "failed"
    [(record, event)] = store.writes
    assert record["error_code"] == "validation_error"
    assert event.payload["error_code"] == "validation_error"
    assert event.payload["error_message"] == "Kaydedilmiş checkpoint çalıştırma sözleşmesine uymuyor."
