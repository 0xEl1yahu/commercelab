"""SQL to DataFrames for the dashboard.

Every money column is integer pence, computed in SQL as ``(amount * 100)::bigint``
(exact for NUMERIC(12,2)); no floats. Windows are half-open: ``start <= created_at < end``.
No query here reads a customer row, so no personal data reaches the
dashboard. The metric functions in ``metrics.py`` are pure and take these frames.
"""

from dataclasses import dataclass
from datetime import datetime

import pandas as pd
import psycopg

_INT = "int64"


def _frame(rows: list, columns: list[str], ints: tuple[str, ...] = (), times: tuple[str, ...] = ()):
    df = pd.DataFrame(rows, columns=columns)
    for col in ints:
        df[col] = df[col].astype(_INT)
    for col in times:
        df[col] = pd.to_datetime(df[col], utc=True)
    return df


def _rows(conn: psycopg.Connection, sql: str, params: tuple = ()) -> list:
    return conn.execute(sql, params).fetchall()


@dataclass(frozen=True)
class OpenState:
    """Orders that need attention right now, whatever the window."""

    awaiting: pd.DataFrame  # order_id: paid, not yet fulfilled
    unknown: pd.DataFrame  # order_id, amount_pence: payments awaiting reconciliation


LINE_COLUMNS = [
    "order_id", "created_at", "status", "product_id", "category",
    "quantity", "line_pence", "cost_pence", "order_total_pence",
]


_LINES_SQL = """
    SELECT o.id, o.created_at, o.status, oi.product_id, p.category, oi.quantity,
           (oi.quantity * oi.unit_price * 100)::bigint,
           (oi.quantity * oi.unit_cost * 100)::bigint,
           (o.total * 100)::bigint
      FROM orders o
      JOIN order_items oi ON oi.order_id = o.id
      JOIN products p ON p.id = oi.product_id
     WHERE {where}
     ORDER BY o.id, oi.product_id
"""


def _lines_frame(rows: list) -> pd.DataFrame:
    return _frame(
        rows, LINE_COLUMNS,
        ints=("order_id", "product_id", "quantity", "line_pence", "cost_pence", "order_total_pence"),
        times=("created_at",),
    )


def load_lines(conn: psycopg.Connection, start: datetime, end: datetime) -> pd.DataFrame:
    """Every order line of every order placed in [start, end), whatever its status."""
    sql = _LINES_SQL.format(where="o.created_at >= %s AND o.created_at < %s")
    return _lines_frame(_rows(conn, sql, (start, end)))


def load_lines_for_orders(conn: psycopg.Connection, order_ids: list[int]) -> pd.DataFrame:
    """Every line of the given orders, whenever they were placed. Same columns as load_lines."""
    if not order_ids:
        return _lines_frame([])
    return _lines_frame(_rows(conn, _LINES_SQL.format(where="o.id = ANY(%s)"), (order_ids,)))


def load_payments(conn: psycopg.Connection, start: datetime, end: datetime) -> pd.DataFrame:
    """Every payment attempt created in [start, end)."""
    rows = _rows(
        conn,
        """
        SELECT order_id, status, (amount * 100)::bigint, created_at
          FROM payments
         WHERE created_at >= %s AND created_at < %s
         ORDER BY id
        """,
        (start, end),
    )
    return _frame(rows, ["order_id", "status", "amount_pence", "created_at"],
                  ints=("order_id", "amount_pence"), times=("created_at",))


def load_refunds(conn: psycopg.Connection, start: datetime, end: datetime) -> pd.DataFrame:
    """Succeeded refunds created in [start, end), keyed by the order they reverse."""
    rows = _rows(
        conn,
        """
        SELECT p.order_id, (r.amount * 100)::bigint, r.created_at
          FROM refunds r
          JOIN payments p ON p.id = r.payment_id
         WHERE r.status = 'succeeded' AND r.created_at >= %s AND r.created_at < %s
         ORDER BY r.id
        """,
        (start, end),
    )
    return _frame(rows, ["order_id", "amount_pence", "created_at"],
                  ints=("order_id", "amount_pence"), times=("created_at",))


def load_open_state(conn: psycopg.Connection) -> OpenState:
    awaiting = _rows(conn, "SELECT id FROM orders WHERE status = 'paid' ORDER BY id")
    unknown = _rows(
        conn,
        "SELECT order_id, (amount * 100)::bigint FROM payments WHERE status = 'unknown' ORDER BY id",
    )
    return OpenState(
        awaiting=_frame(awaiting, ["order_id"], ints=("order_id",)),
        unknown=_frame(unknown, ["order_id", "amount_pence"], ints=("order_id", "amount_pence")),
    )


def load_stock(conn: psycopg.Connection, since: datetime) -> pd.DataFrame:
    """Active products with units available and units sold since ``since`` (sale movements)."""
    rows = _rows(
        conn,
        """
        SELECT p.id, p.name, p.slug, p.category,
               COALESCE(pa.available, 0)::bigint,
               COALESCE(s.sold, 0)::bigint
          FROM products p
          LEFT JOIN product_availability pa ON pa.product_id = p.id
          LEFT JOIN (
                SELECT product_id, sum(-quantity_delta) AS sold
                  FROM stock_movements
                 WHERE reason = 'sale' AND created_at >= %s
                 GROUP BY product_id
          ) s ON s.product_id = p.id
         WHERE p.active
         ORDER BY p.id
        """,
        (since,),
    )
    return _frame(rows, ["product_id", "name", "slug", "category", "available", "sold_28d"],
                  ints=("product_id", "available", "sold_28d"))


def load_latest(conn: psycopg.Connection, limit: int) -> pd.DataFrame:
    """The most recent orders of any status, with the delivery city and line summaries."""
    orders = _rows(
        conn,
        """
        SELECT o.id, o.created_at, o.status, (o.total * 100)::bigint, a.city
          FROM orders o
          LEFT JOIN order_addresses a ON a.order_id = o.id
         ORDER BY o.created_at DESC, o.id DESC
         LIMIT %s
        """,
        (limit,),
    )
    ids = [row[0] for row in orders]
    by_order: dict[int, list[tuple[str, int]]] = {i: [] for i in ids}
    for order_id, name, quantity in _rows(
        conn,
        """
        SELECT order_id, product_name, quantity
          FROM order_items
         WHERE order_id = ANY(%s)
         ORDER BY order_id, product_name COLLATE "C", product_id
        """,
        (ids,),
    ):
        by_order[order_id].append((name, quantity))
    df = _frame(
        [(*row, by_order[row[0]]) for row in orders],
        ["order_id", "created_at", "status", "total_pence", "city", "lines"],
        ints=("order_id", "total_pence"), times=("created_at",),
    )
    return df


def load_categories(conn: psycopg.Connection) -> pd.DataFrame:
    rows = _rows(conn, 'SELECT slug, title FROM categories ORDER BY position, slug COLLATE "C"')
    return _frame(rows, ["slug", "title"])
