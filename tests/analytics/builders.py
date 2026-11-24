"""Short-tuple builders for analytics tests, so metric tests need no database."""

from datetime import UTC, datetime
from decimal import Decimal

import pandas as pd

from commercelab.analytics.load import OpenState

AT = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)

LINE_COLUMNS = [
    "order_id", "created_at", "status", "product_id", "category",
    "quantity", "line_pence", "cost_pence", "order_total_pence",
]


def pence(pounds: str | int) -> int:
    return int(Decimal(str(pounds)) * 100)


def line(order_id, category, price, *, cost="0", qty=1, status="paid", at=AT, product_id=None,
         order_total=None):
    """One order line. price and cost are the line totals in pounds (strings)."""
    price_pence = pence(price)
    return (
        order_id, at, status, product_id or order_id * 100 + len(category), category,
        qty, price_pence, pence(cost), pence(order_total) if order_total is not None else price_pence,
    )


def lines_df(rows) -> pd.DataFrame:
    df = pd.DataFrame(list(rows), columns=LINE_COLUMNS)
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True)
    for col in ("order_id", "product_id", "quantity", "line_pence", "cost_pence", "order_total_pence"):
        df[col] = df[col].astype("int64")
    return df


def empty_lines() -> pd.DataFrame:
    return lines_df([])


def payments_df(rows) -> pd.DataFrame:
    """rows: (order_id, status, pounds)."""
    df = pd.DataFrame(
        [(o, s, pence(a), AT) for o, s, a in rows],
        columns=["order_id", "status", "amount_pence", "created_at"],
    )
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True)
    return df.astype({"order_id": "int64", "amount_pence": "int64"})


def refunds_df(rows) -> pd.DataFrame:
    """rows: (order_id, pounds)."""
    df = pd.DataFrame(
        [(o, pence(a), AT) for o, a in rows], columns=["order_id", "amount_pence", "created_at"]
    )
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True)
    return df.astype({"order_id": "int64", "amount_pence": "int64"})


def open_state(awaiting=(), unknown=()) -> OpenState:
    """awaiting: order ids; unknown: (order_id, pounds)."""
    return OpenState(
        awaiting=pd.DataFrame({"order_id": pd.Series(list(awaiting), dtype="int64")}),
        unknown=pd.DataFrame({
            "order_id": pd.Series([o for o, _ in unknown], dtype="int64"),
            "amount_pence": pd.Series([pence(a) for _, a in unknown], dtype="int64"),
        }),
    )


def stock_df(rows) -> pd.DataFrame:
    """rows: (name, category, available, sold_28d)."""
    df = pd.DataFrame(
        [(i + 1, n, n.lower().replace(" ", "-"), c, a, s) for i, (n, c, a, s) in enumerate(rows)],
        columns=["product_id", "name", "slug", "category", "available", "sold_28d"],
    )
    return df.astype({"product_id": "int64", "available": "int64", "sold_28d": "int64"})


def categories_df(rows) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=["slug", "title"])


def latest_df(rows) -> pd.DataFrame:
    """rows: (order_id, created_at, status, pounds, city, [(name, qty), ...])."""
    df = pd.DataFrame(
        [(o, t, s, pence(a), c, ls) for o, t, s, a, c, ls in rows],
        columns=["order_id", "created_at", "status", "total_pence", "city", "lines"],
    )
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True)
    return df.astype({"order_id": "int64", "total_pence": "int64"})
