from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd

from commercelab.analytics.metrics import (
    category_mix,
    daily_series,
    headline,
    hourly_series,
    latest_orders,
    payments_card,
    stock_watch,
)
from commercelab.analytics.windows import Window
from tests.analytics.builders import (
    categories_df,
    empty_lines,
    latest_df,
    line,
    lines_df,
    open_state,
    payments_df,
    refunds_df,
    stock_df,
)

D = Decimal


def test_revenue_counts_only_paid_and_fulfilled_lines():
    cur = lines_df([
        line(1, "mice", "10.00", status="paid"),
        line(2, "mice", "20.00", status="fulfilled"),
        line(3, "mice", "40.00", status="pending"),
        line(4, "mice", "80.00", status="cancelled"),
    ])
    h = headline(cur, empty_lines(), None)
    assert h.revenue.current == D("30.00")
    assert h.orders.current == 2


def test_category_filter_counts_matching_lines_and_their_orders():
    cur = lines_df([
        line(1, "monitors", "449.00", order_total="458.00"),
        line(1, "cables", "9.00", order_total="458.00"),
        line(2, "cables", "18.00", status="fulfilled"),
    ])
    h = headline(cur, empty_lines(), "monitors")
    assert h.revenue.current == D("449.00") and h.orders.current == 1


def test_revenue_ex_vat_uses_vat_included():
    h = headline(lines_df([line(1, "mice", "119.00")]), empty_lines(), None)
    assert h.revenue_ex_vat == D("99.17")


def test_margin_is_on_ex_vat_revenue():
    h = headline(lines_df([line(1, "mice", "119.00", cost="68.00")]), empty_lines(), None)
    assert h.margin_percent.current == D("31.4")


def test_change_percent_is_none_when_previous_is_zero():
    h = headline(lines_df([line(1, "mice", "10.00")]), empty_lines(), None)
    assert h.revenue.previous == D("0.00")
    assert h.revenue.change_percent is None
    assert h.orders.change_percent is None
    assert h.margin_percent.change_points is None


def test_change_percent_rounds_half_up_to_one_place():
    h = headline(lines_df([line(1, "mice", "110.00")]), lines_df([line(2, "mice", "100.00")]), None)
    assert h.revenue.change_percent == D("10.0")
    h = headline(lines_df([line(1, "mice", "10.01")]), lines_df([line(2, "mice", "10.00")]), None)
    assert h.revenue.change_percent == D("0.1")
    h = headline(lines_df([line(1, "mice", "9.00")]), lines_df([line(2, "mice", "10.00")]), None)
    assert h.revenue.change_percent == D("-10.0")


def test_percentages_keep_one_decimal_place():
    h = headline(lines_df([line(1, "mice", "104.00")]), lines_df([line(2, "mice", "100.00")]), None)
    assert str(h.revenue.change_percent) == "4.0"


def test_margin_change_is_in_points():
    cur = lines_df([line(1, "mice", "120.00", cost="60.00")])   # ex 100.00 -> 40.0
    prev = lines_df([line(2, "mice", "120.00", cost="72.00")])  # ex 100.00 -> 28.0
    assert headline(cur, prev, None).margin_percent.change_points == D("12.0")


def test_average_order_has_no_change_when_either_window_has_no_orders():
    some = lines_df([line(1, "mice", "120.00", cost="60.00")])
    assert headline(empty_lines(), some, None).average_order.change_percent is None
    assert headline(some, empty_lines(), None).average_order.change_percent is None
    assert headline(some, some, None).average_order.change_percent == D("0.0")


def test_empty_window_has_zero_figures_and_no_percentages():
    h = headline(empty_lines(), empty_lines(), None)
    assert h.revenue.current == D("0.00") and h.revenue.change_percent is None
    assert h.revenue_ex_vat == D("0.00")
    assert h.orders.current == 0
    assert h.average_order.current == D("0.00")
    assert h.margin_percent.current is None


def test_average_order_rounds_half_up_to_the_penny():
    cur = lines_df([line(1, "mice", "0.01"), line(2, "mice", "0.00")])
    assert headline(cur, empty_lines(), None).average_order.current == D("0.01")  # 0.005
    cur = lines_df([line(1, "mice", "10.00"), line(2, "mice", "5.01")])
    assert headline(cur, empty_lines(), None).average_order.current == D("7.51")  # 7.505


def test_category_revenues_sum_to_all():
    slugs = ["mice", "monitors", "cables"]
    cur = lines_df([
        line(1, "mice", "19.99"), line(1, "cables", "7.01"),
        line(2, "monitors", "301.37"), line(3, "mice", "42.00", status="pending"),
    ])
    total = headline(cur, empty_lines(), None).revenue.current
    assert sum(headline(cur, empty_lines(), s).revenue.current for s in slugs) == total


def test_daily_series_has_a_point_per_london_day_including_zero_days():
    start = datetime(2026, 11, 18, 0, 0, tzinfo=UTC)
    window = Window(start, datetime(2026, 11, 22, 15, 0, tzinfo=UTC))
    lines = lines_df([line(1, "mice", "10.00", at=start + timedelta(hours=9)),
                      line(2, "mice", "5.00", at=start + timedelta(days=3, hours=9))])
    points = daily_series(lines, window, None)
    assert [p.at.date().isoformat() for p in points] == [
        "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-21", "2026-11-22"]
    assert [p.revenue for p in points] == [D("10.00"), D("0.00"), D("0.00"), D("5.00"), D("0.00")]
    assert all(p.rolling_mean is None for p in points)


def test_daily_series_buckets_by_london_day_across_the_clock_change():
    # 23:30Z on 24 Oct is 00:30 BST on 25 Oct: the next London day.
    start = datetime(2026, 10, 23, 23, 0, tzinfo=UTC)  # 24 Oct 00:00 BST
    window = Window(start, datetime(2026, 10, 26, 12, 0, tzinfo=UTC))
    lines = lines_df([line(1, "mice", "3.00", at=datetime(2026, 10, 24, 23, 30, tzinfo=UTC))])
    points = daily_series(lines, window, None)
    assert [p.revenue for p in points] == [D("0.00"), D("3.00"), D("0.00")]  # 24, 25, 26 Oct


def test_rolling_mean_needs_seven_days_and_uses_the_days_before_the_window():
    first = datetime(2026, 11, 8, 0, 0, tzinfo=UTC)
    rows = [line(i + 1, "mice", str(10 + i), at=first + timedelta(days=i, hours=12)) for i in range(10)]
    # days 8..17 Nov earn 10..19. Window is 14..17 Nov: the first needs 6 days before it.
    window = Window(datetime(2026, 11, 14, 0, 0, tzinfo=UTC), datetime(2026, 11, 17, 18, 0, tzinfo=UTC))
    points = daily_series(lines_df(rows), window, None, history_from=first)
    assert [p.revenue for p in points] == [D("16.00"), D("17.00"), D("18.00"), D("19.00")]
    # 14 Nov: mean of 8..14 Nov = (10+..+16)/7 = 13; 15 Nov: 14; ...
    assert [p.rolling_mean for p in points] == [D("13.00"), D("14.00"), D("15.00"), D("16.00")]
    # With no earlier data, the first six days have no mean.
    short = daily_series(lines_df(rows), Window(first, first + timedelta(days=8, hours=18)), None)
    assert [p.rolling_mean is None for p in short] == [True] * 6 + [False] * 3


def test_rolling_mean_rounds_half_up_to_a_penny():
    first = datetime(2026, 11, 8, 0, 0, tzinfo=UTC)
    rows = [line(1, "mice", "0.04", at=first + timedelta(hours=12))]  # 4p / 7 = 0.57p -> 0.01
    rows += [line(i + 1, "mice", "0.00", at=first + timedelta(days=i, hours=12)) for i in range(1, 7)]
    points = daily_series(lines_df(rows), Window(first, first + timedelta(days=6, hours=18)), None)
    assert points[-1].rolling_mean == D("0.01")


def test_hourly_series_for_today_runs_to_the_current_hour():
    start = datetime(2026, 11, 24, 0, 0, tzinfo=UTC)
    window = Window(start, datetime(2026, 11, 24, 3, 40, tzinfo=UTC))
    lines = lines_df([line(1, "mice", "10.00", at=start + timedelta(hours=1, minutes=5)),
                      line(2, "mice", "2.50", at=start + timedelta(hours=1, minutes=55)),
                      line(3, "mice", "9.00", at=start + timedelta(hours=3, minutes=39))])
    points = hourly_series(lines, window, None)
    assert [p.at.hour for p in points] == [0, 1, 2, 3]
    assert [p.revenue for p in points] == [D("0.00"), D("12.50"), D("0.00"), D("9.00")]
    assert all(p.rolling_mean is None for p in points)


def test_series_respect_the_category_filter():
    start = datetime(2026, 11, 24, 0, 0, tzinfo=UTC)
    window = Window(start, start + timedelta(hours=2, minutes=1))
    lines = lines_df([line(1, "mice", "10.00", at=start), line(2, "cables", "4.00", at=start)])
    assert hourly_series(lines, window, "cables")[0].revenue == D("4.00")


def test_category_mix_lists_every_category_in_position_order_and_marks_selected():
    cats = categories_df([("keyboards", "Keyboards"), ("mice", "Mice"), ("cables", "Cables")])
    lines = lines_df([line(1, "cables", "9.00"), line(2, "mice", "20.00"),
                      line(3, "mice", "5.00", status="cancelled")])
    mix = category_mix(lines, cats, "mice")
    assert [(m.slug, m.title, m.revenue, m.selected) for m in mix] == [
        ("keyboards", "Keyboards", D("0.00"), False),
        ("mice", "Mice", D("20.00"), True),
        ("cables", "Cables", D("9.00"), False),
    ]
    assert not any(m.selected for m in category_mix(lines, cats, None))


def test_stock_watch_orders_sold_out_then_low_then_short_cover_max_six():
    stock = stock_df([
        ("Healthy", "mice", 500, 28),         # 500 days
        ("Short B", "mice", 20, 56),          # 20 / 2 = 10 days
        ("Short A", "mice", 13, 28),          # 13 days
        ("Low Two", "mice", 4, 0),
        ("Low One", "mice", 1, 28),
        ("Out Slow", "mice", 0, 1),
        ("Out Fast", "mice", 0, 90),
        ("Never Sold", "mice", 50, 0),        # no cover figure, not at risk
        ("Edge 14", "mice", 14, 28),          # exactly 14 days: not short
    ])
    rows = stock_watch(stock, None)
    assert [(r.name, r.status, r.days_cover) for r in rows] == [
        ("Out Fast", "sold_out", 0),
        ("Out Slow", "sold_out", 0),
        ("Low One", "low", 1),
        ("Low Two", "low", None),
        ("Short B", "short_cover", 10),
        ("Short A", "short_cover", 13),
    ]
    assert len(stock_watch(stock, None, limit=3)) == 3


def test_stock_watch_cover_is_floored_and_filtered_by_category():
    stock = stock_df([("A", "mice", 10, 28 * 3), ("B", "cables", 0, 5)])  # 10/3 = 3.33 -> 3
    assert [(r.name, r.days_cover) for r in stock_watch(stock, "mice")] == [("A", 3)]


def test_failure_rate_is_failed_over_all_attempts():
    pays = payments_df([(i, "succeeded", "10.00") for i in range(1, 8)] + [(8, "failed", "10.00")])
    card = payments_card(pays, refunds_df([]), empty_lines(), empty_lines(), open_state(), None)
    assert card.failure_rate_percent == D("12.5")


def test_no_attempts_means_no_failure_rate_and_no_refund_percent():
    card = payments_card(payments_df([]), refunds_df([]), empty_lines(), empty_lines(), open_state(), None)
    assert card.failure_rate_percent is None and card.refund_percent is None
    assert card.awaiting_fulfilment == 0 and card.unknown_count == 0
    assert card.unknown_amount == D("0.00")


def test_refund_percent_is_refunds_over_revenue():
    lines = lines_df([line(1, "mice", "300.00"), line(2, "mice", "200.00")])
    card = payments_card(payments_df([]), refunds_df([(1, "30.00")]), lines, lines, open_state(), None)
    assert card.refund_percent == D("6.0")


def test_refunds_are_allocated_to_category_lines_by_share():
    lines = lines_df([
        line(1, "monitors", "200.00", order_total="300.00"),
        line(1, "cables", "100.00", order_total="300.00"),
    ])
    refunds = refunds_df([(1, "30.00")])
    card = payments_card(payments_df([]), refunds, lines, lines, open_state(), "monitors")
    assert card.refund_percent == D("10.0")  # 20.00 of 200.00
    other = payments_card(payments_df([]), refunds, lines, lines, open_state(), "cables")
    assert other.refund_percent == D("10.0")  # 10.00 of 100.00


def test_daily_mean_of_a_sparse_category_counts_quiet_days_as_zero():
    first = datetime(2026, 11, 8, 0, 0, tzinfo=UTC)
    window = Window(first + timedelta(days=6), first + timedelta(days=12, hours=18))
    rows = [line(i + 1, "mice", "10.00", at=first + timedelta(days=i, hours=12)) for i in range(13)]
    rows += [line(100 + i, "cables", f"{i - 5}.00", at=first + timedelta(days=i, hours=13)) for i in range(6, 13)]
    points = daily_series(lines_df(rows), window, "cables", history_from=first)
    # cables sold 1..7 pounds on the window's seven days, nothing before: means 1/7 .. 28/7
    assert [p.rolling_mean for p in points] == [
        D("0.14"), D("0.43"), D("0.86"), D("1.43"), D("2.14"), D("3.00"), D("4.00")]


def test_refunds_per_category_sum_to_the_unfiltered_total_and_ignore_widening():
    window = lines_df([line(1, "monitors", "200.00", order_total="300.00"),
                       line(1, "cables", "100.00", order_total="300.00"),
                       line(2, "cables", "100.00")])
    old = lines_df([line(9, "monitors", "100.00", at=datetime(2026, 1, 5, tzinfo=UTC)),
                    line(10, "cables", "999.00", at=datetime(2026, 1, 5, tzinfo=UTC))])
    wide = pd.concat([window, old], ignore_index=True)
    refunds = refunds_df([(1, "30.00"), (9, "20.00")])  # order 9 predates the window

    def pct(category, filter_lines):
        return payments_card(payments_df([]), refunds, window, filter_lines, open_state(), category).refund_percent

    # revenue: monitors 200, cables 200, all 400 (order 9 is outside the window)
    assert pct(None, wide) == D("7.5")    # 30.00 / 400.00
    assert pct("monitors", wide) == D("10.0")  # 20 / 200
    assert pct("cables", wide) == D("5.0")     # 10 / 200
    assert pct("monitors", wide) * 200 + pct("cables", wide) * 200 == pct(None, wide) * 400
    assert pct("cables", window) == pct("cables", wide)  # more history for filtering: same %
    assert pct("monitors", window) == pct("monitors", wide)


def test_unknown_and_awaiting_are_filtered_by_category():
    lines = lines_df([
        line(1, "monitors", "200.00"), line(2, "cables", "9.00"), line(3, "cables", "5.00"),
    ])
    state = open_state(awaiting=[1, 2, 3], unknown=[(2, "9.00"), (3, "5.00"), (1, "200.00")])
    everything = payments_card(payments_df([]), refunds_df([]), lines, lines, state, None)
    assert (everything.awaiting_fulfilment, everything.unknown_count) == (3, 3)
    assert everything.unknown_amount == D("214.00")
    cables = payments_card(payments_df([]), refunds_df([]), lines, lines, state, "cables")
    assert (cables.awaiting_fulfilment, cables.unknown_count) == (2, 2)
    assert cables.unknown_amount == D("14.00")


def test_failure_rate_is_filtered_by_category():
    lines = lines_df([line(1, "mice", "1.00"), line(2, "mice", "1.00"), line(3, "cables", "1.00")])
    pays = payments_df([(1, "failed", "1.00"), (2, "succeeded", "1.00"), (3, "succeeded", "1.00")])
    assert payments_card(pays, refunds_df([]), lines, lines, open_state(), "mice").failure_rate_percent == D("50.0")
    assert payments_card(pays, refunds_df([]), lines, lines, open_state(), "cables").failure_rate_percent == D("0.0")


def _latest():
    t = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
    return latest_df([
        (1, t, "paid", "25.00", "Leeds", [("Desk Mat", 2), ("USB-C Cable", 1)]),
        (2, t + timedelta(minutes=5), "cancelled", "9.00", "York", [("USB-C Cable", 1)]),
        (3, t + timedelta(minutes=9), "pending", "30.00", None, [("Desk Mat", 1)]),
    ])


def test_latest_orders_include_every_status_and_no_personal_data():
    lines = lines_df([line(1, "desk", "25.00", status="paid"), line(2, "cables", "9.00", status="cancelled"),
                      line(3, "desk", "30.00", status="pending")])
    latest = latest_orders(_latest(), lines, None)
    assert [o.status for o in latest] == ["pending", "cancelled", "paid"]  # newest first
    assert not {"name", "email", "phone"} & set(asdict(latest[0]))
    oldest = latest[2]
    assert oldest.reference == "CL-00001" and oldest.amount == D("25.00") and oldest.city == "Leeds"
    assert [(x.name, x.quantity) for x in oldest.lines] == [("Desk Mat", 2), ("USB-C Cable", 1)]
    assert latest[0].city is None


def test_latest_orders_filter_by_category_and_limit():
    lines = lines_df([line(1, "desk", "25.00"), line(2, "cables", "9.00"), line(3, "desk", "30.00")])
    assert [o.reference for o in latest_orders(_latest(), lines, "desk")] == ["CL-00003", "CL-00001"]
    assert len(latest_orders(_latest(), lines, None, limit=2)) == 2
