"""One dashboard snapshot: load the rows (load.py), compute the figures (metrics.py).

Which rows each figure needs:
  - window lines (orders placed in the current window): headline, category mix and
    the refund-% denominator; the previous window's lines for the comparison;
  - series lines, from six London days before the window, so the first day has
    a full 7-day mean (history_from is always passed explicitly);
  - filter lines: every line of every order the category filter must place,
    whatever its date: window orders, open (awaiting or unknown) orders, orders
    behind the window's payments and refunds, and the latest-orders candidates.

All reads happen on one connection, inside one repeatable-read transaction
when the connection is idle, so every panel describes the same moment.
"""

import threading
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal, TypeVar

import pandas as pd
import psycopg

from commercelab.analytics import insights, load, metrics
from commercelab.analytics.live import ActivityHub
from commercelab.analytics.windows import LONDON, Range, windows_for
from commercelab.api.models import DashboardOut, InsightsOut
from commercelab.data.db import read_snapshot

_T = TypeVar("_T")

LATEST = 8
# Newest orders fetched before a category filter, so eight usually remain.
LATEST_CANDIDATES = 200
CACHE_SIZE = 64
# Snapshots are built as of `now` floored to this, so a cached one is at most
# this far behind the clock (and never behind the data: the version sees to that).
BUCKET_MINUTES = 5


class UnknownCategory(Exception):
    def __init__(self, slug: str):
        super().__init__(f"Unknown category: {slug}")
        self.slug = slug


# --- the cache ----------------------------------------------------------------------

def time_bucket(now: datetime) -> datetime:
    """``now`` as a UTC instant, floored to 5 minutes."""
    utc = now.astimezone(UTC)
    return utc.replace(minute=utc.minute - utc.minute % BUCKET_MINUTES, second=0, microsecond=0)


def dashboard_key(category: str | None, range_: Range, version: int, now: datetime) -> tuple:
    """A snapshot stays valid until the data changes (version) or the 5-minute bucket turns."""
    return (category, range_, version, time_bucket(now))


class DashboardCache:
    """The most recently used snapshots, built once per key however many tabs ask.

    Safe across the threads FastAPI runs sync routes in. A request that arrives
    while its key is being built waits for that build instead of starting another.
    """

    def __init__(self, maxsize: int = CACHE_SIZE):
        self._maxsize = maxsize
        self._items: OrderedDict[tuple, Any] = OrderedDict()
        self._building: dict[tuple, threading.Lock] = {}
        self._lock = threading.Lock()

    def _get(self, key: tuple) -> Any | None:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
            return None

    def get_or_build(self, key: tuple, build: Callable[[], _T]) -> _T:
        if (hit := self._get(key)) is not None:
            return hit
        with self._lock:
            in_progress = self._building.setdefault(key, threading.Lock())
        with in_progress:
            if (hit := self._get(key)) is not None:
                return hit  # built while we waited
            try:
                value = build()
            finally:
                with self._lock:
                    self._building.pop(key, None)
            with self._lock:
                self._items[key] = value
                self._items.move_to_end(key)
                while len(self._items) > self._maxsize:
                    self._items.popitem(last=False)
            return value


def dashboard_snapshot(
    conn: psycopg.Connection,
    cache: DashboardCache,
    hub: ActivityHub,
    *,
    category: str | None,
    range_: Range,
    now: datetime,
) -> DashboardOut:
    """The cached snapshot for this version and time bucket.

    The bucket is only in the cache key, so comparisons and today's hours move every
    5 minutes even in a quiet shop. The snapshot is built with the real `now` of the
    first request in the bucket: its data is never behind a change (a notification
    bumps the version and forces a rebuild), while the previous window's end may lag
    the clock by up to 5 minutes. While the listener is down, a fresh one every time.
    """
    version = hub.version  # read before building: a change during the build means a rebuild
    bucket = time_bucket(now)

    def build() -> DashboardOut:
        return build_dashboard(
            conn, category=category, range_=range_, now=now, data_version=version
        )

    if not hub.connected:  # a change now would go unheard, so nothing is reused
        return build()
    return cache.get_or_build(dashboard_key(category, range_, version, bucket), build)


# --- building -----------------------------------------------------------------------

def _london_midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=LONDON)


def _between(lines: pd.DataFrame, start: datetime, end: datetime) -> pd.DataFrame:
    return lines[(lines["created_at"] >= start) & (lines["created_at"] < end)]


def _ids(*frames: pd.DataFrame) -> set[int]:
    return {int(i) for frame in frames for i in frame["order_id"]}


def build_dashboard(
    conn: psycopg.Connection,
    *,
    category: str | None,
    range_: Range,
    now: datetime,
    data_version: int = 0,
) -> DashboardOut:
    """The whole dashboard for one category (or None) and range, as of ``now``."""
    cur, prev = windows_for(range_, now)
    history_from = _london_midnight(
        cur.start.astimezone(LONDON).date() - timedelta(days=metrics.ROLLING_DAYS - 1)
    )

    with read_snapshot(conn):
        categories = load.load_categories(conn)
        if category is not None and category not in set(categories["slug"]):
            raise UnknownCategory(category)

        # One read covers the previous window, the series history and the window.
        loaded = load.load_lines(conn, min(prev.start, history_from), cur.end)
        window_lines = _between(loaded, cur.start, cur.end)
        prev_lines = _between(loaded, prev.start, prev.end)
        series_lines = _between(loaded, history_from, cur.end)

        payments = load.load_payments(conn, cur.start, cur.end)
        cohort = window_lines.loc[window_lines["status"].isin(metrics.COUNTED), "order_id"]
        refunds = load.load_refunds_for_orders(conn, sorted({int(value) for value in cohort}), now)
        aftercare = load.load_aftercare(conn)
        open_state = load.load_open_state(conn)
        stock = load.load_stock(conn, now - timedelta(days=metrics.COVER_WINDOW_DAYS))
        latest = load.load_latest(conn, LATEST if category is None else LATEST_CANDIDATES)

        wanted = _ids(window_lines, payments, refunds, open_state.awaiting, open_state.unknown,
                      latest)
        have = _ids(loaded)
        lines_for_filter = pd.concat(
            [loaded[loaded["order_id"].isin(wanted)],
             load.load_lines_for_orders(conn, sorted(wanted - have))],
            ignore_index=True,
        )

    if range_ == "today":
        series_unit, series = "hour", metrics.hourly_series(window_lines, cur, category)
    else:
        series_unit = "day"
        series = metrics.daily_series(series_lines, cur, category, history_from=history_from)

    return DashboardOut.model_validate({
        "generated_at": now,
        "data_version": data_version,
        "category": category,
        "range": range_,
        "window_start": cur.start,
        "window_end": cur.end,
        "series_unit": series_unit,
        "headline": metrics.headline(window_lines, prev_lines, category),
        "series": series,
        "categories": metrics.category_mix(window_lines, categories, category),
        "stock": metrics.stock_watch(stock, category),
        "payments": metrics.payments_card(
            payments, refunds, window_lines, lines_for_filter, open_state, category
        ),
        "latest_orders": metrics.latest_orders(latest, lines_for_filter, category, LATEST),
        "requests": aftercare,
    }, from_attributes=True)


def insights_snapshot(
    conn: psycopg.Connection,
    cache: DashboardCache,
    hub: ActivityHub,
    *,
    horizon_days: Literal[14, 30],
    now: datetime,
) -> InsightsOut:
    """Cached insights snapshot for /admin/insights, bypassing cache when LISTEN is down."""
    version = hub.version
    bucket = time_bucket(now)

    def build() -> InsightsOut:
        return build_insights(conn, horizon_days=horizon_days, now=now)

    if not hub.connected:
        return build()
    return cache.get_or_build(("insights", horizon_days, version, bucket), build)


def build_insights(
    conn: psycopg.Connection,
    *,
    horizon_days: Literal[14, 30],
    now: datetime,
) -> InsightsOut:
    """RFM, basket affinity, demand forecast, and supply-chain intelligence from one snapshot."""
    today_london = now.astimezone(LONDON).date()
    forecast_start = _london_midnight(today_london - timedelta(days=180))
    forecast_end = _london_midnight(today_london)
    since_28d = now - timedelta(days=metrics.COVER_WINDOW_DAYS)

    with read_snapshot(conn):
        rfm_orders = load.load_rfm_orders(conn, as_of=now)
        order_products = load.load_order_products(conn, as_of=now)
        daily_sales = load.load_daily_sales(conn, start=forecast_start, end=forecast_end)
        stock_df = load.load_supply_chain(conn, since_28d=since_28d, as_of=now)

    forecast = insights.compute_demand_forecast(daily_sales, as_of=now, horizon_days=horizon_days)
    supply_chain = insights.compute_supply_chain(
        stock_df, horizon_days=horizon_days, demand_multiplier=forecast["demand_multiplier"]
    )
    rfm = insights.compute_rfm(rfm_orders, as_of=now)
    affinity = insights.compute_basket_affinity(order_products)

    return InsightsOut.model_validate({
        "generated_at": now,
        "horizon_days": horizon_days,
        "forecast": forecast,
        "supply_chain": supply_chain,
        "rfm": rfm,
        "basket_affinity": affinity,
    })
