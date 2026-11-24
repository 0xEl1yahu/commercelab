"""Live updates: one LISTEN connection per process, fanned out to every SSE stream.

Triggers on orders, payments, refunds and inventory send ``pg_notify('shop_activity', '')``
when a change commits (see db.sql). ``ActivityHub.run`` holds a dedicated
connection (not from the pool) listening on that channel. Each notification,
and each (re)connect, since changes may have been missed while disconnected,
bumps ``version``. The dashboard cache is keyed by it, and every subscribed
stream is told the new number.

Everything here runs on the event loop: ``run`` as a task started in the app's
lifespan, the streams as response bodies. Nothing blocks.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import psycopg

log = logging.getLogger(__name__)

CHANNEL = "shop_activity"
# Shown in pg_stat_activity, so the listener is easy to find (and, in tests, to cut off).
LISTENER_NAME = "commercelab-activity"
PING_SECONDS = 15.0
CONNECT_TIMEOUT_SECONDS = 5


class ActivityHub:
    """The shop's data version, and the queues of everyone waiting to hear it changed."""

    def __init__(
        self,
        *,
        min_backoff: float = 1.0,
        max_backoff: float = 30.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.version = 0
        # True while LISTEN is active. While it is not, a change could go unheard,
        # so nothing keyed by `version` may be reused.
        self.connected = False
        self._min_backoff = min_backoff
        self._max_backoff = max_backoff
        self._sleep = sleep
        self._subscribers: set[asyncio.Queue[int]] = set()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def bump(self) -> int:
        """A change happened: increase the version and tell every subscriber."""
        self.version += 1
        for queue in self._subscribers:
            # Each queue holds one item: a slow reader only needs the latest version.
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(self.version)
        return self.version

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[int]]:
        queue: asyncio.Queue[int] = asyncio.Queue(maxsize=1)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)

    async def run(self, url: str) -> None:
        """LISTEN until cancelled, reconnecting with backoff (1 s doubling to 30 s)."""
        delay = self._min_backoff
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    url,
                    autocommit=True,
                    application_name=LISTENER_NAME,
                    connect_timeout=CONNECT_TIMEOUT_SECONDS,
                ) as conn:
                    await conn.execute(f"LISTEN {CHANNEL}")
                    delay = self._min_backoff
                    self.connected = True
                    self.bump()  # whatever changed while we were not listening
                    async for _ in conn.notifies():
                        self.bump()
            except Exception as exc:  # noqa: BLE001 - any failure: reconnect. CancelledError is not an Exception
                log.warning("activity listener lost (%s); retrying in %ss", exc, delay)
            finally:
                self.connected = False
            await self._sleep(delay)
            delay = min(delay * 2, self._max_backoff)

    @asynccontextmanager
    async def listening(self, url: str) -> AsyncIterator[None]:
        """Run the listener as a background task for the duration of the block."""
        task = asyncio.create_task(self.run(url), name=LISTENER_NAME)
        try:
            yield
        finally:
            task.cancel()
            # wait() never raises the task's own CancelledError, so a cancellation
            # of the caller still propagates.
            await asyncio.wait([task])


def _event(version: int) -> str:
    return f"event: activity\ndata: {version}\n\n"


async def activity_events(
    hub: ActivityHub, *, until: datetime, ping_seconds: float = PING_SECONDS
) -> AsyncIterator[str]:
    """The SSE body: the current version, then one event per change, a ping when quiet.

    Ends when ``until`` (the token's expiry) passes; the browser's EventSource then
    reconnects with a fresh token. A client disconnect cancels the response, and
    leaving ``subscribe`` unsubscribes.
    """
    async with hub.subscribe() as queue:
        yield _event(hub.version)
        while (remaining := (until - datetime.now(UTC)).total_seconds()) > 0:
            try:
                async with asyncio.timeout(min(ping_seconds, remaining)):
                    version = await queue.get()
            except TimeoutError:
                if ping_seconds < remaining:
                    yield ": ping\n\n"
                continue
            yield _event(version)
