"""build_dashboard wires the loaders to the metrics; DashboardCache keeps one build per change."""

import threading
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

import psycopg
import pytest
from psycopg.pq import TransactionStatus

from commercelab.analytics.dashboard import (
    DashboardCache,
    UnknownCategory,
    build_dashboard,
    dashboard_key,
    dashboard_snapshot,
    time_bucket,
)
from commercelab.analytics.live import ActivityHub
from commercelab.analytics.windows import LONDON
from commercelab.api.models import DashboardOut
from commercelab.domain.orders import order_reference
from tests.conftest import SEED_END_DATE

# The morning after the seed's last day: "today" has no orders yet.
NOW = datetime.combine(SEED_END_DATE + timedelta(days=1), time(9), tzinfo=LONDON)


# --- the cache ----------------------------------------------------------------------

def test_cache_builds_once_per_version():
    hub, cache, calls = ActivityHub(), DashboardCache(), []

    def build():
        calls.append(hub.version)
        return f"snapshot {hub.version}"

    def key():
        return dashboard_key(None, "30d", hub.version, NOW)

    assert cache.get_or_build(key(), build) == "snapshot 0"
    assert cache.get_or_build(key(), build) == "snapshot 0"
    assert calls == [0]
    hub.bump()
    assert cache.get_or_build(key(), build) == "snapshot 1"
    assert calls == [0, 1]


def test_cache_key_changes_with_the_five_minute_bucket():
    same_bucket = NOW + timedelta(minutes=4, seconds=59, microseconds=999999)
    assert dashboard_key("mice", "7d", 3, NOW) == dashboard_key("mice", "7d", 3, same_bucket)
    assert dashboard_key("mice", "7d", 3, NOW) != dashboard_key("mice", "7d", 3, NOW + timedelta(minutes=5))
    assert dashboard_key("mice", "7d", 3, NOW) != dashboard_key("mice", "7d", 3, NOW - timedelta(microseconds=1))
    assert dashboard_key("mice", "7d", 3, NOW) != dashboard_key(None, "7d", 3, NOW)
    assert dashboard_key("mice", "7d", 3, NOW) != dashboard_key("mice", "30d", 3, NOW)


def test_time_bucket_floors_to_five_minutes_in_utc():
    at = datetime(2026, 6, 1, 17, 7, 42, 123, tzinfo=LONDON)  # BST: 16:07:42 UTC
    assert time_bucket(at) == datetime(2026, 6, 1, 16, 5, tzinfo=UTC)
    assert time_bucket(time_bucket(at)) == time_bucket(at)


def test_cache_keeps_the_64_most_recently_used():
    cache, calls = DashboardCache(), []

    def build_for(n):
        def build():
            calls.append(n)
            return n
        return build

    for n in range(64):
        cache.get_or_build(("k", n), build_for(n))
    cache.get_or_build(("k", 0), build_for(0))  # 0 is now the most recent; 1 the oldest
    cache.get_or_build(("k", 64), build_for(64))  # evicts 1
    calls.clear()
    cache.get_or_build(("k", 0), build_for(0))
    cache.get_or_build(("k", 1), build_for(1))
    assert calls == [1]


def test_cache_builds_once_when_requests_arrive_during_a_build():
    cache, calls = DashboardCache(), []
    building, release = threading.Event(), threading.Event()

    def build():
        calls.append(1)
        if len(calls) == 1:
            building.set()
            assert release.wait(5)
        return "snapshot"

    first = threading.Thread(target=cache.get_or_build, args=(("k",), build))
    first.start()
    assert building.wait(5)
    second = threading.Thread(target=cache.get_or_build, args=(("k",), build))
    second.start()
    second.join(0.2)
    assert second.is_alive(), "the second request should wait for the build in progress"
    release.set()
    first.join(5)
    second.join(5)
    assert calls == [1]


def test_a_failed_build_is_not_cached():
    cache = DashboardCache()

    def fail():
        raise UnknownCategory("toasters")

    with pytest.raises(UnknownCategory):
        cache.get_or_build(("k",), fail)
    assert cache.get_or_build(("k",), lambda: "built") == "built"


def test_snapshot_reuses_the_cache_only_while_the_listener_is_connected(conn):
    hub, cache = ActivityHub(), DashboardCache()

    def snapshot():
        return dashboard_snapshot(conn, cache, hub, category=None, range_="7d", now=NOW)

    assert snapshot() is not snapshot()  # not listening: a change could go unheard
    hub.connected = True
    first = snapshot()
    assert snapshot() is first
    hub.bump()
    assert snapshot() is not first and snapshot().data_version == 1


def test_snapshot_builds_once_per_bucket_as_of_the_first_request(conn, seeded):
    hub, cache = ActivityHub(), DashboardCache()
    hub.connected = True

    def snapshot(now):
        return dashboard_snapshot(conn, cache, hub, category=None, range_="today", now=now)

    first_now = NOW + timedelta(minutes=1)
    first = snapshot(first_now)
    assert snapshot(NOW + timedelta(minutes=4, seconds=59)) is first  # same bucket, no change
    assert first.window_end == first.generated_at == first_now  # the real now, not the bucket
    later_now = NOW + timedelta(minutes=5, seconds=1)
    later = snapshot(later_now)
    assert later is not first
    assert later.window_end == later.generated_at == later_now


def test_an_order_after_the_bucket_start_appears_once_the_version_bumps(conn, seeded):
    hub, cache = ActivityHub(), DashboardCache()
    hub.connected = True
    now = NOW + timedelta(minutes=3)  # bucket starts at NOW

    def snapshot():
        return dashboard_snapshot(conn, cache, hub, category=None, range_="today", now=now)

    assert snapshot().headline.orders.current == 0
    conn.execute(
        "UPDATE orders SET created_at = %s WHERE id = ("
        "SELECT id FROM orders WHERE status IN ('paid', 'fulfilled') ORDER BY id LIMIT 1)",
        [NOW + timedelta(minutes=2)],
    )  # committed after the bucket start, before now
    hub.bump()  # what the NOTIFY does
    assert snapshot().headline.orders.current == 1


def _counted_orders_between(conn, start, end) -> int:
    return conn.execute(
        "SELECT count(*) FROM orders WHERE status IN ('paid', 'fulfilled') "
        "AND created_at >= %s AND created_at < %s", [start, end],
    ).fetchone()[0]


def test_next_bucket_moves_the_previous_window_end_forward(conn, seeded):
    # A counted order placed yesterday at t: the previous window of "today" ends at
    # now's time of day, so a build in t's bucket (at or before t) excludes it and a
    # build from the next bucket on includes it.
    yesterday = datetime.combine(SEED_END_DATE, time(), tzinfo=LONDON)
    placed = conn.execute(
        "SELECT created_at FROM orders WHERE status IN ('paid', 'fulfilled') "
        "AND created_at >= %s AND created_at < %s ORDER BY created_at LIMIT 1",
        [yesterday + timedelta(hours=8), yesterday + timedelta(hours=20)],
    ).fetchone()[0]
    bucket_yesterday = time_bucket(placed)
    hub, cache = ActivityHub(), DashboardCache()
    hub.connected = True
    figures = []
    for bucket in (bucket_yesterday, bucket_yesterday + timedelta(minutes=5)):
        now = bucket + timedelta(days=1, minutes=2)  # mid-bucket, today
        snapshot = dashboard_snapshot(conn, cache, hub, category=None, range_="today", now=now)
        expected = _counted_orders_between(conn, yesterday, now - timedelta(days=1))
        assert snapshot.headline.orders.previous == expected
        figures.append(expected)
    assert figures[1] >= figures[0]


# --- build_dashboard ----------------------------------------------------------------

def test_dashboard_today_on_fresh_seed_is_empty_but_valid(conn, seeded):
    snapshot = build_dashboard(conn, category=None, range_="today", now=NOW, data_version=4)
    assert isinstance(snapshot, DashboardOut)
    assert (snapshot.range, snapshot.category, snapshot.data_version) == ("today", None, 4)
    assert snapshot.window_start == datetime.combine(NOW.date(), time(), tzinfo=LONDON)
    assert snapshot.window_end == NOW and snapshot.generated_at == NOW
    assert snapshot.headline.orders.current == 0
    assert snapshot.headline.revenue.current == Decimal("0.00")
    assert snapshot.series_unit == "hour"
    assert len(snapshot.series) == 10  # 00:00 to 09:00
    assert all(p.revenue == 0 and p.rolling_mean is None for p in snapshot.series)
    assert len(snapshot.categories) == 9
    assert len(snapshot.latest_orders) == 8  # the feed is not limited to the window


def test_thirty_days_panels_agree_and_the_mean_has_its_history(conn, seeded):
    snapshot = build_dashboard(conn, category=None, range_="30d", now=NOW)
    revenue = snapshot.headline.revenue.current
    assert revenue > 0 and snapshot.headline.orders.previous > 0
    assert snapshot.series_unit == "day" and len(snapshot.series) == 30
    assert sum(p.revenue for p in snapshot.series) == revenue
    assert sum(c.revenue for c in snapshot.categories) == revenue
    # The six days before the window were loaded, so even the first point has a mean.
    assert all(p.rolling_mean is not None for p in snapshot.series)


def test_category_revenues_sum_to_all(conn, seeded):
    everything = build_dashboard(conn, category=None, range_="7d", now=NOW)
    total = everything.headline.revenue.current
    slugs = [c.slug for c in everything.categories]
    per_category = [
        build_dashboard(conn, category=slug, range_="7d", now=NOW) for slug in slugs
    ]
    assert sum(s.headline.revenue.current for s in per_category) == total
    for slug, snapshot in zip(slugs, per_category, strict=True):
        assert [c.slug for c in snapshot.categories if c.selected] == [slug]


def _orders_with_a_line_in(conn, category: str, where: str) -> set[int]:
    return {row[0] for row in conn.execute(
        "SELECT DISTINCT o.id FROM orders o JOIN order_items oi ON oi.order_id = o.id "
        f"JOIN products p ON p.id = oi.product_id WHERE p.category = %s AND {where}",
        [category],
    )}


def test_category_filter_keeps_open_orders_placed_before_the_window(conn, seeded):
    # "today" has no orders, so only orders placed earlier can be awaiting fulfilment.
    counted = 0
    for category in ("keyboards", "monitors", "laptops", "cables"):
        expected = _orders_with_a_line_in(conn, category, "o.status = 'paid'")
        card = build_dashboard(conn, category=category, range_="today", now=NOW).payments
        assert card.awaiting_fulfilment == len(expected)
        counted += len(expected)
    assert counted > 0


def test_category_filter_still_lists_eight_latest_orders(conn, seeded):
    category = "cables"
    newest = [row[0] for row in conn.execute(
        "SELECT id FROM orders ORDER BY created_at DESC, id DESC LIMIT 200"
    )]
    in_category = _orders_with_a_line_in(conn, category, "TRUE")
    expected = [order_reference(i) for i in newest if i in in_category][:8]
    assert set(newest[:8]) - in_category, "the unfiltered newest eight must include others"
    snapshot = build_dashboard(conn, category=category, range_="30d", now=NOW)
    assert [o.reference for o in snapshot.latest_orders] == expected
    assert len(expected) == 8


def test_unknown_category_raises_before_loading(conn, seeded):
    with pytest.raises(UnknownCategory, match="Unknown category: toasters"):
        build_dashboard(conn, category="toasters", range_="30d", now=NOW)


@pytest.mark.concurrency
def test_an_idle_connection_reads_in_its_own_transaction_and_is_left_idle(committed_db):
    with psycopg.connect(committed_db, autocommit=True) as conn:
        snapshot = build_dashboard(conn, category=None, range_="ytd", now=NOW)
        assert conn.info.transaction_status == TransactionStatus.IDLE
    assert snapshot.categories == [] and snapshot.latest_orders == []
