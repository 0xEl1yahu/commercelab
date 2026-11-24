"""The dashboard's figures: pure pandas over the frames from ``load.py``.

No SQL and no I/O here. Money stays integer pence inside DataFrames and becomes
``Decimal`` only in the result dataclasses. Rounding is half up and lives in two
helpers (``_half_up`` for whole pence, ``_percent`` for one-place percentages), so
no float ever carries money. ``category`` is a category slug or None for "all".

Frames and what they must contain are spelled out in each function's docstring:
``daily_series`` takes ``history_from``; ``payments_card`` and ``latest_orders`` take
separate window-only and filter-membership line frames.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from math import floor
from typing import Literal

import pandas as pd

from commercelab.analytics.load import OpenState
from commercelab.analytics.windows import LONDON, Window
from commercelab.domain.orders import order_reference
from commercelab.domain.pricing import PENNY, vat_included

COUNTED = ("paid", "fulfilled")
LOW_STOCK = 5
SHORT_COVER_DAYS = 14
COVER_WINDOW_DAYS = 28
ROLLING_DAYS = 7


# --- rounding, in one place ---------------------------------------------------------

def _half_up(value: Fraction) -> int:
    """Round to a whole number, halves away from zero."""
    sign = -1 if value < 0 else 1
    return sign * floor(abs(value) + Fraction(1, 2))


def _money(pence: int | Fraction) -> Decimal:
    return (Decimal(_half_up(Fraction(pence))) / 100).quantize(PENNY)


def _percent(numerator: int | Fraction, denominator: int | Fraction) -> Decimal:
    """numerator / denominator as a percentage to one place, half up. Denominator must be > 0."""
    tenths = _half_up(Fraction(numerator) * 1000 / Fraction(denominator))
    return Decimal(tenths).scaleb(-1)  # keeps the one decimal place: 4.0, not 4


# --- result types -------------------------------------------------------------------

@dataclass(frozen=True)
class MoneyFigure:
    current: Decimal
    previous: Decimal
    change_percent: Decimal | None


@dataclass(frozen=True)
class CountFigure:
    current: int
    previous: int
    change_percent: Decimal | None


@dataclass(frozen=True)
class PercentFigure:
    current: Decimal | None
    previous: Decimal | None
    change_points: Decimal | None


@dataclass(frozen=True)
class Headline:
    revenue: MoneyFigure
    revenue_ex_vat: Decimal
    orders: CountFigure
    average_order: MoneyFigure
    margin_percent: PercentFigure


@dataclass(frozen=True)
class SeriesPoint:
    at: datetime
    revenue: Decimal
    rolling_mean: Decimal | None


@dataclass(frozen=True)
class CategoryShare:
    slug: str
    title: str
    revenue: Decimal
    selected: bool


@dataclass(frozen=True)
class StockRow:
    name: str
    slug: str
    available: int
    status: Literal["sold_out", "low", "short_cover"]
    days_cover: int | None


@dataclass(frozen=True)
class PaymentsCard:
    awaiting_fulfilment: int
    failure_rate_percent: Decimal | None
    unknown_count: int
    unknown_amount: Decimal
    refund_percent: Decimal | None


@dataclass(frozen=True)
class LatestLine:
    name: str
    quantity: int


@dataclass(frozen=True)
class LatestOrder:
    reference: str
    placed_at: datetime
    status: Literal["pending", "paid", "fulfilled", "cancelled"]
    amount: Decimal
    city: str | None
    lines: list[LatestLine]


# --- selection ----------------------------------------------------------------------

def _in_category(lines: pd.DataFrame, category: str | None) -> pd.DataFrame:
    return lines if category is None else lines[lines["category"] == category]


def _counted(lines: pd.DataFrame, category: str | None) -> pd.DataFrame:
    """Lines of paid or fulfilled orders, narrowed to the category."""
    return _in_category(lines[lines["status"].isin(COUNTED)], category)


def _order_ids(lines: pd.DataFrame, category: str | None) -> set[int]:
    """Orders with at least one line in the category (all orders when no category)."""
    return {int(i) for i in _in_category(lines, category)["order_id"].unique()}


def _only_orders(frame: pd.DataFrame, lines: pd.DataFrame, category: str | None) -> pd.DataFrame:
    if category is None:
        return frame
    return frame[frame["order_id"].isin(_order_ids(lines, category))]


# --- headline -----------------------------------------------------------------------

@dataclass(frozen=True)
class _Totals:
    revenue: int
    cost: int
    orders: int

    @property
    def ex_vat(self) -> int:
        return self.revenue - int(vat_included(_money(self.revenue)) * 100)

    @property
    def average(self) -> int | Fraction:
        return Fraction(self.revenue, self.orders) if self.orders else 0

    @property
    def margin(self) -> Decimal | None:
        return _percent(self.ex_vat - self.cost, self.ex_vat) if self.ex_vat > 0 else None


def _totals(lines: pd.DataFrame, category: str | None) -> _Totals:
    counted = _counted(lines, category)
    return _Totals(
        revenue=int(counted["line_pence"].sum()),
        cost=int(counted["cost_pence"].sum()),
        orders=int(counted["order_id"].nunique()),
    )


def _change_percent(current: int | Fraction, previous: int | Fraction) -> Decimal | None:
    return _percent(current - previous, previous) if previous else None


def headline(cur_lines: pd.DataFrame, prev_lines: pd.DataFrame, category: str | None) -> Headline:
    cur, prev = _totals(cur_lines, category), _totals(prev_lines, category)
    margin_points = (
        cur.margin - prev.margin if cur.margin is not None and prev.margin is not None else None
    )
    return Headline(
        revenue=MoneyFigure(_money(cur.revenue), _money(prev.revenue),
                            _change_percent(cur.revenue, prev.revenue)),
        revenue_ex_vat=_money(cur.ex_vat),
        orders=CountFigure(cur.orders, prev.orders, _change_percent(cur.orders, prev.orders)),
        average_order=MoneyFigure(_money(cur.average), _money(prev.average),
                                  _change_percent(cur.average, prev.average)
                                  if cur.orders and prev.orders else None),
        margin_percent=PercentFigure(cur.margin, prev.margin, margin_points),
    )


# --- series -------------------------------------------------------------------------

def _london_midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=LONDON)


def daily_series(
    lines: pd.DataFrame,
    window: Window,
    category: str | None,
    history_from: datetime | None = None,
) -> list[SeriesPoint]:
    """Revenue per London day across the window, with a trailing 7-day mean.

    ``lines`` holds every order line placed in [``history_from``, window.end), all
    categories and statuses. ``history_from`` says how far back the loader looked
    (use window.start minus 6 London days for a full mean); it defaults to
    window.start, meaning no history. Days in the loaded range with no sales are
    zero, so a sparse category still gets a mean. The mean of fewer than seven
    loaded days is None.
    """
    counted = _counted(lines, category)
    first_day, last_day = window.start.astimezone(LONDON).date(), window.end.astimezone(LONDON).date()
    days = counted["created_at"].dt.tz_convert(LONDON).dt.date
    per_day = counted["line_pence"].groupby(days).sum()
    begin = min(first_day, history_from.astimezone(LONDON).date()) if history_from else first_day
    per_day = per_day[[begin <= d <= last_day for d in per_day.index]]
    every = [begin + timedelta(days=i) for i in range((last_day - begin).days + 1)]
    revenue = per_day.reindex(every, fill_value=0).astype("int64")
    # Rolling over integer pence; the sum of whole numbers is exact in float64.
    rolling = revenue.rolling(ROLLING_DAYS, min_periods=ROLLING_DAYS).sum()
    return [
        SeriesPoint(
            at=_london_midnight(day),
            revenue=_money(int(revenue[day])),
            rolling_mean=None if pd.isna(rolling[day])
            else _money(Fraction(int(rolling[day]), ROLLING_DAYS)),
        )
        for day in every
        if day >= first_day
    ]


def hourly_series(lines: pd.DataFrame, window: Window, category: str | None) -> list[SeriesPoint]:
    """Revenue per hour from the window's start to the hour it ends in. No rolling mean."""
    counted = _counted(lines, category)
    hours = counted["created_at"].dt.floor("h")
    per_hour = {ts.to_pydatetime(): int(v) for ts, v in counted["line_pence"].groupby(hours).sum().items()}
    at = window.start.replace(minute=0, second=0, microsecond=0)
    last = window.end.replace(minute=0, second=0, microsecond=0)
    points = []
    while at <= last:
        points.append(SeriesPoint(at.astimezone(LONDON), _money(per_hour.get(at, 0)), None))
        at += timedelta(hours=1)
    return points


# --- category mix -------------------------------------------------------------------

def category_mix(lines: pd.DataFrame, categories: pd.DataFrame, category: str | None) -> list[CategoryShare]:
    per_category = _counted(lines, None).groupby("category")["line_pence"].sum()
    return [
        CategoryShare(slug, title, _money(int(per_category.get(slug, 0))), slug == category)
        for slug, title in zip(categories["slug"], categories["title"], strict=True)
    ]


# --- stock --------------------------------------------------------------------------

_STOCK_RANK = {"sold_out": 0, "low": 1, "short_cover": 2}


def stock_watch(stock: pd.DataFrame, category: str | None, limit: int = 6) -> list[StockRow]:
    """Sold out, then low, then under 14 days of cover; worst first, at most ``limit``."""
    candidates = []
    for row in _in_category(stock, category).itertuples():
        available, sold = int(row.available), int(row.sold_28d)
        cover = available * COVER_WINDOW_DAYS // sold if sold else None
        if available == 0:
            status, order = "sold_out", (-sold, row.name)  # most demand first
        elif available <= LOW_STOCK:
            status, order = "low", (available, row.name)
        elif sold and available * COVER_WINDOW_DAYS < SHORT_COVER_DAYS * sold:
            status, order = "short_cover", (cover, row.name)
        else:
            continue
        candidates.append((_STOCK_RANK[status], order, StockRow(row.name, row.slug, available, status, cover)))
    candidates.sort(key=lambda c: (c[0], c[1]))
    return [row for _, _, row in candidates[:limit]]


# --- orders and payments ------------------------------------------------------------

def _refund_allocation(refunds: pd.DataFrame, lines: pd.DataFrame, category: str | None) -> Fraction:
    """Refund pence attributable to the category: each refund times the category's share of its order."""
    if category is None:
        return Fraction(int(refunds["amount_pence"].sum()))
    in_category = lines[lines["category"] == category].groupby("order_id")["line_pence"].sum()
    totals = lines.groupby("order_id")["order_total_pence"].first()
    allocated = Fraction(0)
    for order_id, amount in zip(refunds["order_id"], refunds["amount_pence"], strict=True):
        share, total = int(in_category.get(order_id, 0)), int(totals.get(order_id, 0))
        if share and total:
            allocated += Fraction(int(amount) * share, total)
    return allocated


def payments_card(
    payments: pd.DataFrame,
    refunds: pd.DataFrame,
    window_lines: pd.DataFrame,
    lines_for_filter: pd.DataFrame,
    open_state: OpenState,
    category: str | None,
) -> PaymentsCard:
    """Open-order counts, payment failure rate and refund share.

    ``window_lines``: the order lines placed in the current window only. They are the
    refund-% denominator (counted revenue, in the category).
    ``lines_for_filter``: lines of every order the category filter must place, whatever
    its date: the window's orders, the open (awaiting and unknown) orders and the orders
    behind the window's refunds. It decides category membership and the refund shares,
    and never feeds a denominator, so widening it changes nothing but who is included.
    """
    attempts = _only_orders(payments, lines_for_filter, category)
    failed = int((attempts["status"] == "failed").sum())
    unknown = _only_orders(open_state.unknown, lines_for_filter, category)
    revenue = int(_counted(window_lines, category)["line_pence"].sum())
    refunded = _refund_allocation(
        _only_orders(refunds, lines_for_filter, category), lines_for_filter, category
    )
    return PaymentsCard(
        awaiting_fulfilment=int(
            _only_orders(open_state.awaiting, lines_for_filter, category)["order_id"].nunique()
        ),
        failure_rate_percent=_percent(failed, len(attempts)) if len(attempts) else None,
        unknown_count=int(unknown["order_id"].nunique()),
        unknown_amount=_money(int(unknown["amount_pence"].sum())),
        refund_percent=_percent(refunded, revenue) if revenue else None,
    )


def latest_orders(
    latest: pd.DataFrame, lines_for_filter: pd.DataFrame, category: str | None, limit: int = 8
) -> list[LatestOrder]:
    """The newest orders of any status: reference, time, status, amount, city and line summary.

    Customer name, email and phone are never in these frames. Under a category, only
    orders with a line in it (per ``lines_for_filter``) are kept.
    """
    chosen = _only_orders(latest, lines_for_filter, category)
    chosen = chosen.sort_values(["created_at", "order_id"], ascending=False).head(limit)
    return [
        LatestOrder(
            reference=order_reference(int(row.order_id)),
            placed_at=row.created_at.to_pydatetime(),
            status=row.status,
            amount=_money(int(row.total_pence)),
            city=None if pd.isna(row.city) else row.city,
            lines=[LatestLine(name, int(quantity)) for name, quantity in row.lines],
        )
        for row in chosen.itertuples()
    ]
