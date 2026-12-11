from datetime import UTC, datetime, timedelta

import pandas as pd

from commercelab.analytics import load

START = datetime(2025, 1, 1, tzinfo=UTC)
END = datetime(2027, 1, 1, tzinfo=UTC)


def test_loaders_return_pence_columns(conn, seeded):
    lines = load.load_lines(conn, START, END)
    assert list(lines.columns) == [
        "order_id", "created_at", "status", "product_id", "category",
        "quantity", "line_pence", "cost_pence", "order_total_pence",
    ]
    assert len(lines) > 1000
    for col in ("line_pence", "cost_pence", "order_total_pence", "quantity"):
        assert lines[col].dtype == "int64"
    assert str(lines["created_at"].dt.tz) == "UTC"
    # an order's total is the sum of its lines, in pence
    sums = lines.groupby("order_id")["line_pence"].sum()
    totals = lines.groupby("order_id")["order_total_pence"].first()
    assert (sums == totals).all()

    payments = load.load_payments(conn, START, END)
    assert list(payments.columns) == ["order_id", "status", "amount_pence", "created_at"]
    assert payments["amount_pence"].dtype == "int64" and len(payments) > 0

    refunds = load.load_refunds(conn, START, END)
    assert list(refunds.columns) == ["order_id", "amount_pence", "created_at"]
    assert refunds["amount_pence"].dtype == "int64"

    state = load.load_open_state(conn)
    assert list(state.awaiting.columns) == ["order_id"]
    assert list(state.unknown.columns) == ["order_id", "amount_pence"]

    stock = load.load_stock(conn, END - timedelta(days=28))
    assert list(stock.columns) == ["product_id", "name", "slug", "category", "available", "sold_28d"]
    assert stock["available"].dtype == "int64" and stock["sold_28d"].dtype == "int64"
    assert (stock["sold_28d"] >= 0).all()

    latest = load.load_latest(conn, 8)
    assert list(latest.columns) == ["order_id", "created_at", "status", "total_pence", "city", "lines"]
    assert len(latest) == 8
    assert latest["created_at"].is_monotonic_decreasing
    names = [n for n, _ in latest.iloc[0]["lines"]]
    assert names == sorted(names)

    categories = load.load_categories(conn)
    assert list(categories.columns) == ["slug", "title"]
    assert categories["slug"].iloc[0] == "keyboards" and len(categories) == 9


def test_load_lines_window_is_half_open(conn, seeded):
    lines = load.load_lines(conn, START, END)
    cut = lines["created_at"].sort_values().iloc[len(lines) // 2].to_pydatetime()
    before = load.load_lines(conn, START, cut)
    after = load.load_lines(conn, cut, END)
    assert len(before) + len(after) == len(lines)


def test_metric_loaders_never_read_customer_data():
    import inspect

    source = inspect.getsource(load).split("def load_aftercare(", 1)[0]
    for word in ("customers", "email", "phone"):
        assert word not in source.lower()


def test_lines_for_orders_are_those_orders_lines_whatever_their_date(conn, seeded):
    lines = load.load_lines(conn, START, END)
    ids = [int(i) for i in lines["order_id"].unique()[[0, 5, -1]]]
    by_id = load.load_lines_for_orders(conn, ids)
    expected = lines[lines["order_id"].isin(ids)].reset_index(drop=True)
    pd.testing.assert_frame_equal(by_id, expected)
    empty = load.load_lines_for_orders(conn, [])
    assert list(empty.columns) == list(lines.columns) and len(empty) == 0
