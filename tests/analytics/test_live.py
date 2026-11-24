"""ActivityHub: one LISTEN connection, a version number, fan-out to every SSE stream.

The hub tests commit for real (NOTIFY is delivered at commit), so they use
committed_db. The stream tests need no database.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from commercelab.analytics.live import LISTENER_NAME, ActivityHub, activity_events

TIMEOUT = 5  # seconds the hub may take to react


@pytest.fixture
def anyio_backend():
    return "asyncio"


@asynccontextmanager
async def running(hub: ActivityHub, url: str):
    task = asyncio.create_task(hub.run(url))
    try:
        yield task
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def _commit_a_watched_change(url: str, sku: str) -> None:
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as writer:
        await writer.execute(
            "INSERT INTO categories (slug, title) VALUES ('kitchen', 'Kitchen') "
            "ON CONFLICT DO NOTHING"
        )
        product_id = (await (await writer.execute(
            "INSERT INTO products (sku, slug, name, brand, category, price, unit_cost) "
            "VALUES (%s, %s, 'Mug', 'Testco', 'kitchen', 8.50, 3.10) RETURNING id",
            [sku, sku.lower()],
        )).fetchone())[0]
        await writer.execute(  # inventory is watched; categories and products are not
            "INSERT INTO inventory (product_id, on_hand) VALUES (%s, 5)", [product_id]
        )


async def _next(queue: asyncio.Queue[int]) -> int:
    return await asyncio.wait_for(queue.get(), TIMEOUT)


# --- the hub, against PostgreSQL ----------------------------------------------------

@pytest.mark.anyio
@pytest.mark.concurrency
async def test_hub_bumps_on_committed_change(committed_db):
    hub = ActivityHub()
    async with hub.subscribe() as queue, running(hub, committed_db):
        assert await _next(queue) == 1  # connected: a bump, since changes may have been missed
        assert hub.connected
        await _commit_a_watched_change(committed_db, "MUG-1")
        assert await _next(queue) == 2
    assert hub.version == 2
    assert not hub.connected  # cancelled: no longer listening


@pytest.mark.anyio
@pytest.mark.concurrency
async def test_hub_fans_out_to_every_subscriber(committed_db):
    hub = ActivityHub()
    async with hub.subscribe() as first, hub.subscribe() as second, running(hub, committed_db):
        assert (await _next(first), await _next(second)) == (1, 1)
        await _commit_a_watched_change(committed_db, "MUG-1")
        assert (await _next(first), await _next(second)) == (2, 2)


@pytest.mark.anyio
@pytest.mark.concurrency
async def test_hub_reconnects_and_bumps_after_connection_loss(committed_db):
    hub = ActivityHub()
    async with hub.subscribe() as queue, running(hub, committed_db):
        assert await _next(queue) == 1
        async with await psycopg.AsyncConnection.connect(committed_db, autocommit=True) as admin:
            terminated = await (await admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE application_name = %s AND datname = current_database()",
                [LISTENER_NAME],
            )).fetchall()
        assert terminated == [(True,)]
        assert await _next(queue) == 2  # reconnected (after the 1 s backoff)
        await _commit_a_watched_change(committed_db, "MUG-1")
        assert await _next(queue) == 3  # and listening again


@pytest.mark.anyio
async def test_hub_backs_off_while_the_database_is_unreachable():
    delays: list[float] = []
    five = asyncio.Event()

    async def record(seconds: float) -> None:
        delays.append(seconds)
        if len(delays) == 5:
            five.set()
        await asyncio.sleep(0)

    hub = ActivityHub(min_backoff=0.01, max_backoff=0.04, sleep=record)
    task = asyncio.create_task(hub.run("postgresql://127.0.0.1:1/nowhere?connect_timeout=1"))
    await asyncio.wait_for(five.wait(), TIMEOUT)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert delays[:5] == [0.01, 0.02, 0.04, 0.04, 0.04]
    assert hub.version == 0 and not hub.connected  # never connected, so never bumped


# --- subscribers --------------------------------------------------------------------

@pytest.mark.anyio
async def test_a_slow_subscriber_keeps_only_the_latest_version():
    hub = ActivityHub()
    async with hub.subscribe() as queue:
        hub.bump()
        hub.bump()
        assert hub.bump() == 3
        assert queue.qsize() == 1 and queue.get_nowait() == 3


@pytest.mark.anyio
async def test_leaving_subscribe_unsubscribes():
    hub = ActivityHub()
    async with hub.subscribe():
        assert hub.subscriber_count == 1
    assert hub.subscriber_count == 0


# --- the SSE stream -----------------------------------------------------------------

def _soon(seconds: float) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=seconds)


@pytest.mark.anyio
async def test_stream_sends_the_version_then_each_bump():
    hub = ActivityHub()
    hub.version = 7
    stream = activity_events(hub, until=_soon(60))
    assert await anext(stream) == "event: activity\ndata: 7\n\n"
    hub.bump()
    assert await asyncio.wait_for(anext(stream), TIMEOUT) == "event: activity\ndata: 8\n\n"
    await stream.aclose()
    assert hub.subscriber_count == 0  # closing the stream (a disconnect) unsubscribes


@pytest.mark.anyio
async def test_stream_pings_when_quiet():
    hub = ActivityHub()
    stream = activity_events(hub, until=_soon(60), ping_seconds=0.05)
    await anext(stream)
    assert await asyncio.wait_for(anext(stream), TIMEOUT) == ": ping\n\n"
    await stream.aclose()


@pytest.mark.anyio
async def test_stream_ends_when_the_token_expires():
    hub = ActivityHub()
    stream = activity_events(hub, until=_soon(0.1), ping_seconds=60)
    chunks = [chunk async for chunk in stream]
    assert chunks == ["event: activity\ndata: 0\n\n"]
    assert hub.subscriber_count == 0


@pytest.mark.anyio
async def test_stream_for_an_expired_token_ends_after_the_first_event():
    hub = ActivityHub()
    chunks = [chunk async for chunk in activity_events(hub, until=_soon(-1))]
    assert chunks == ["event: activity\ndata: 0\n\n"]
