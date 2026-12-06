"""Run ordering, relay leases, and publisher confirms against PostgreSQL."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import os
from uuid import UUID, uuid4

import asyncpg
import pytest

from messaging.contracts import AgentEnvelope, Producer
from messaging.job_store import JobStore
from messaging.outbox import OutboxRelay, RelayBatchResult
from messaging.publisher import PublishResult
from messaging.wire import compose_run_envelope


DB_URL = os.environ.get("AGENT_TEST_DB_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="Requires an isolated migrated PostgreSQL test database")
CREATED_AT = datetime(2026, 10, 22, tzinfo=timezone.utc)


@asynccontextmanager
async def outbox():
    pool = await asyncpg.create_pool(DB_URL, min_size=1, max_size=4)
    schema = f"outbox_test_{uuid4().hex}"
    try:
        await pool.execute(f"CREATE SCHEMA {schema}")
        await pool.execute(f"CREATE TABLE {schema}.outbox_events (LIKE agent.outbox_events INCLUDING ALL)")
        yield pool, JobStore(pool, schema=schema), schema
    finally:
        await pool.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        await pool.close()


async def queue_event(pool, schema, *, run_id, sequence, offset, terminal=False):
    payload = {"event_sequence": sequence}
    if terminal:
        payload.update(selected_mode="fast", run_intent="general", source_scope="general",
                       answer="Completed.", citations=[], usage={"run_id": run_id, "recorded_at": "2026-10-22T00:00:00Z"})
    else:
        payload.update(kind="run_started", message="Started.")
    fields = dict(
        schema_version=2, message_type="agent.run.completed" if terminal else "agent.run.progressed",
        correlation_id=str(uuid4()), occurred_at="2026-10-22T00:00:00Z",
        payload=payload,
    )
    if run_id is None:
        event = AgentEnvelope(**fields, message_id=str(uuid4()), producer=Producer.AGENT_PY)
    else:
        event = compose_run_envelope(**fields, run_id=run_id, conversation_id=str(uuid4()))
    outbox_id = uuid4()
    await pool.execute(
        f"INSERT INTO {schema}.outbox_events "
        "(outbox_id,message_id,message_type,exchange,routing_key,envelope,created_at) "
        "VALUES ($1,$2,$3,'blog.agent.events',$4,$5::jsonb,$6)",
        outbox_id, UUID(event.message_id), event.message_type, f"{event.message_type}.v2",
        event.model_dump_json(exclude_none=True), CREATED_AT + timedelta(seconds=offset),
    )
    return outbox_id


def test_claims_one_head_per_run_in_creation_order_without_blocking_unscoped_events():
    async def scenario():
        async with outbox() as (pool, store, schema):
            run_id = str(uuid4())
            successor = await queue_event(pool, schema, run_id=run_id, sequence=2, offset=0, terminal=True)
            other = await queue_event(pool, schema, run_id=str(uuid4()), sequence=1, offset=2)
            unscoped_first = await queue_event(pool, schema, run_id=None, sequence=0, offset=1)
            unscoped_second = await queue_event(pool, schema, run_id=None, sequence=0, offset=3)
            head = await queue_event(pool, schema, run_id=run_id, sequence=1, offset=4)

            rows = await store.claim_outbox_batch(limit=10)
            assert [row["outbox_id"] for row in rows] == [unscoped_first, other, unscoped_second, head]
            assert await store.claim_outbox_batch(limit=10) == []

            head_claim = rows[-1]
            assert await store.mark_outbox_published(head, publish_attempts=head_claim["publish_attempts"])
            rows = await store.claim_outbox_batch(limit=10)
            assert [row["outbox_id"] for row in rows] == [successor]

    asyncio.run(scenario())


def test_concurrent_relays_cannot_claim_a_successor_while_the_head_is_leased():
    async def scenario():
        async with outbox() as (pool, store, schema):
            run_id = str(uuid4())
            head = await queue_event(pool, schema, run_id=run_id, sequence=1, offset=0)
            await queue_event(pool, schema, run_id=run_id, sequence=2, offset=1, terminal=True)
            other_store = JobStore(pool, schema=schema)

            batches = await asyncio.gather(store.claim_outbox_batch(limit=1), other_store.claim_outbox_batch(limit=1))
            assert [row["outbox_id"] for batch in batches for row in batch] == [head]

    asyncio.run(scenario())


def test_relay_waits_for_head_confirmation_and_keeps_other_runs_moving():
    async def scenario():
        async with outbox() as (pool, store, schema):
            run_id, other_run_id = str(uuid4()), str(uuid4())
            await queue_event(pool, schema, run_id=run_id, sequence=1, offset=0)
            await queue_event(pool, schema, run_id=run_id, sequence=2, offset=1, terminal=True)
            await queue_event(pool, schema, run_id=other_run_id, sequence=1, offset=2)
            published = []

            class Publisher:
                async def publish_envelope(self, event):
                    published.append((event.run_id, event.payload["event_sequence"]))
                    if len(published) == 1:
                        return PublishResult(confirmed=False, detail="Broker confirm was not received")
                    return PublishResult(confirmed=True)

            relay = OutboxRelay(store, Publisher(), batch_size=3)
            assert await relay.run_once() == RelayBatchResult(claimed=2, published=1, failed=1)
            assert published == [(run_id, 1), (other_run_id, 1)]

            assert await relay.run_once() == RelayBatchResult(claimed=2, published=2, failed=0)
            assert published == [(run_id, 1), (other_run_id, 1), (run_id, 1), (run_id, 2)]
            assert await relay.run_once() == RelayBatchResult(claimed=0, published=0, failed=0)

    asyncio.run(scenario())


@pytest.mark.parametrize("old_confirmed", [False, True], ids=["late-failure", "late-confirm"])
def test_expired_relay_cannot_update_a_reclaimed_head(old_confirmed):
    async def scenario():
        async with outbox() as (pool, store, schema):
            run_id = str(uuid4())
            head = await queue_event(pool, schema, run_id=run_id, sequence=1, offset=0)
            successor = await queue_event(pool, schema, run_id=run_id, sequence=2, offset=1, terminal=True)

            class Publisher:
                def __init__(self, confirmed):
                    self.confirmed = confirmed
                    self.started = asyncio.Event()
                    self.finish = asyncio.Event()
                    self.message_id = None

                async def publish_envelope(self, event):
                    self.message_id = event.message_id
                    self.started.set()
                    await self.finish.wait()
                    return PublishResult(confirmed=self.confirmed, detail="Failed to confirm")

            expired = Publisher(old_confirmed)
            current = Publisher(True)
            previous_task = asyncio.create_task(OutboxRelay(store, expired, batch_size=1).run_once())
            current_task = None
            try:
                await asyncio.wait_for(expired.started.wait(), timeout=5)
                await pool.execute(f"UPDATE {schema}.outbox_events SET claimed_until = now() - interval '1 second' "
                                   "WHERE outbox_id = $1", head)
                current_task = asyncio.create_task(OutboxRelay(store, current, batch_size=1).run_once())
                await asyncio.wait_for(current.started.wait(), timeout=5)
                assert expired.message_id == current.message_id
                pending_query = (f"SELECT claimed_until, published_at, last_error FROM {schema}.outbox_events "
                                 "WHERE outbox_id = $1")
                claimed = await pool.fetchrow(pending_query, head)

                expired.finish.set()
                assert await previous_task == RelayBatchResult(claimed=1, published=0, failed=1)
                assert await pool.fetchrow(pending_query, head) == claimed
                assert await store.claim_outbox_batch(limit=10) == []

                current.finish.set()
                assert await current_task == RelayBatchResult(claimed=1, published=1, failed=0)
                rows = await store.claim_outbox_batch(limit=10)
                assert [row["outbox_id"] for row in rows] == [successor]
            finally:
                expired.finish.set()
                current.finish.set()
                tasks = [previous_task] if current_task is None else [previous_task, current_task]
                await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(scenario())
