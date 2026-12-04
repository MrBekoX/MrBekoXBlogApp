"""The persisted job deadline bounds fresh and resumed workflows."""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from agent_core.checkpoint.models import CheckpointKind
from agent_core.checkpoint.resume import save_checkpoint
from agent_core.entrypoints import PreparedRun
from agent_core.errors import AgentErrorCode, PortError
from agent_core.models import AgentOutcome, RunStatus, SourceScope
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


class FixtureCheckpoints:
    def __init__(self):
        self.latest = None

    async def save(self, run_id, checkpoint_id, payload):
        self.latest = checkpoint_id, payload

    async def load_latest(self, run_id):
        if self.latest is None:
            raise PortError(AgentErrorCode.NOT_FOUND, "No fixture checkpoint")
        return self.latest


def make_claimed(*, recovered):
    started_at = datetime.now(timezone.utc)
    deadline_at = started_at + timedelta(seconds=0.5)
    payload = make_execution_payload()
    envelope = make_envelope_for(
        str(uuid4()), str(uuid4()), str(uuid4()), payload, deadline_at=deadline_at,
    )
    return ClaimedJob(
        job_id=uuid4(), run_id=envelope.run_id, conversation_id=envelope.conversation_id,
        origin_message_id=envelope.message_id, payload=payload, envelope=envelope,
        queue_class="fast", deadline_at=deadline_at, execution_attempt=2 if recovered else 1,
        fencing_token=7, accepted_at=started_at, started_at=started_at, recovered=recovered,
    )


@pytest.mark.parametrize("stage", ["route", "fresh", "resume"])
def test_claimed_worker_stops_in_flight_work_at_original_deadline(monkeypatch, stage):
    async def scenario():
        store = RecordingStore()
        checkpoints = FixtureCheckpoints()
        worker = ExecutionWorker(
            store, ExecutionDependencies(model=object()),
            settings=WorkerSettings(worker_id="deadline-test"),
            checkpoint_store=checkpoints,
        )
        claimed = make_claimed(recovered=stage == "resume")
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
