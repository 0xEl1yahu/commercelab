"""SQL to DataFrames for the dashboard.

Every money column is integer pence, computed in SQL as ``(amount * 100)::bigint``
(exact for NUMERIC(12,2)); no floats. Windows are half-open: ``start <= created_at < end``.
Only the authenticated aftercare queue reads the order customer display name.
The metric functions in ``metrics.py`` are pure and take these frames.
"""

from dataclasses import dataclass
from datetime import datetime

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from commercelab.domain.orders import order_reference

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


def load_refunds_for_orders(
    conn: psycopg.Connection, order_ids: list[int], as_of: datetime,
) -> pd.DataFrame:
    """Successful refunds on the same placement cohort used for revenue."""
    rows = _rows(
        conn,
        """
        SELECT p.order_id, (r.amount * 100)::bigint, r.created_at
        FROM refunds r JOIN payments p ON p.id = r.payment_id
        WHERE p.order_id = ANY(%s) AND r.status = 'succeeded' AND r.updated_at <= %s
        ORDER BY r.id
        """,
        (order_ids, as_of),
    )
    return _frame(rows, ["order_id", "amount_pence", "created_at"],
                  ints=("order_id", "amount_pence"), times=("created_at",))


def load_rfm_orders(conn: psycopg.Connection, *, as_of: datetime) -> pd.DataFrame:
    """Paid/fulfilled orders with net-of-refund pence, grouped by buyer id only (no PII)."""
    rows = _rows(
        conn,
        """
        SELECT o.id, o.customer_id, o.created_at,
               (o.total * 100)::bigint - COALESCE(ref.refunded_pence, 0)::bigint AS net_pence
          FROM orders o
          LEFT JOIN (
                SELECT p.order_id, sum((r.amount * 100)::bigint) AS refunded_pence
                  FROM refunds r
                  JOIN payments p ON p.id = r.payment_id
                 WHERE r.status = 'succeeded' AND r.updated_at <= %s
                 GROUP BY p.order_id
          ) ref ON ref.order_id = o.id
         WHERE o.status IN ('paid', 'fulfilled') AND o.created_at < %s
         ORDER BY o.id
        """,
        (as_of, as_of),
    )
    return _frame(
        rows, ["order_id", "customer_id", "created_at", "net_pence"],
        ints=("order_id", "customer_id", "net_pence"), times=("created_at",),
    )


def load_order_products(conn: psycopg.Connection, *, as_of: datetime) -> pd.DataFrame:
    """Distinct active products per paid/fulfilled order up to as_of."""
    rows = _rows(
        conn,
        """
        SELECT DISTINCT oi.order_id, p.id, p.sku, p.name, p.slug, p.category
          FROM order_items oi
          JOIN orders o ON o.id = oi.order_id
          JOIN products p ON p.id = oi.product_id
         WHERE o.status IN ('paid', 'fulfilled') AND o.created_at < %s AND p.active
         ORDER BY oi.order_id, p.id
        """,
        (as_of,),
    )
    return _frame(
        rows, ["order_id", "product_id", "sku", "product_name", "slug", "category"],
        ints=("order_id", "product_id"),
    )


def load_daily_sales(conn: psycopg.Connection, *, start: datetime, end: datetime) -> pd.DataFrame:
    """Gross paid/fulfilled order totals in [start, end) for demand forecasting."""
    rows = _rows(
        conn,
        """
        SELECT o.created_at, (o.total * 100)::bigint
          FROM orders o
         WHERE o.status IN ('paid', 'fulfilled')
           AND o.created_at >= %s AND o.created_at < %s
         ORDER BY o.created_at, o.id
        """,
        (start, end),
    )
    return _frame(rows, ["created_at", "total_pence"], ints=("total_pence",), times=("created_at",))


def load_supply_chain(conn: psycopg.Connection, *, since_28d: datetime, as_of: datetime) -> pd.DataFrame:
    """Active products with price, unit_cost, lead_time_days, available stock, and 28d sales."""
    rows = _rows(
        conn,
        """
        SELECT p.id, p.sku, p.name, p.slug, p.category,
               (p.price * 100)::bigint,
               (p.unit_cost * 100)::bigint,
               p.lead_time_days,
               COALESCE(pa.available, 0)::bigint,
               COALESCE(s.sold, 0)::bigint
          FROM products p
          LEFT JOIN product_availability pa ON pa.product_id = p.id
          LEFT JOIN (
                SELECT product_id, sum(-quantity_delta) AS sold
                  FROM stock_movements
                 WHERE reason = 'sale' AND created_at >= %s AND created_at < %s
                 GROUP BY product_id
          ) s ON s.product_id = p.id
         WHERE p.active
         ORDER BY p.id
        """,
        (since_28d, as_of),
    )
    return _frame(
        rows,
        [
            "product_id", "sku", "name", "slug", "category",
            "price_pence", "unit_cost_pence", "lead_time_days", "available", "sold_28d",
        ],
        ints=("product_id", "price_pence", "unit_cost_pence", "lead_time_days", "available", "sold_28d"),
    )


def load_aftercare(conn: psycopg.Connection) -> dict:
    """Staff work queue, independent of the dashboard's analytics filters."""
    def with_references(rows: list[dict]) -> list[dict]:
        return [{**row, "reference": order_reference(row["order_id"])} for row in rows]

    with conn.cursor(row_factory=dict_row) as cur:
        open_requests = cur.execute(
            """
            SELECT q.id, q.order_id, c.id AS customer_number, coalesce(a.name, c.name) AS customer_name,
                   q.kind, CASE WHEN q.kind = 'cancel' THEN o.total END AS amount, q.undo_until
            FROM order_requests q
            JOIN orders o ON o.id = q.order_id JOIN customers c ON c.id = o.customer_id
            LEFT JOIN order_addresses a ON a.order_id = o.id
            WHERE q.status = 'open' ORDER BY q.undo_until, q.id
            """
        ).fetchall()
        refund_queue = """
            SELECT r.id, o.id AS order_id, c.id AS customer_number, coalesce(a.name, c.name) AS customer_name,
                   r.source, r.status, r.amount
            FROM refunds r JOIN payments p ON p.id = r.payment_id
            JOIN orders o ON o.id = p.order_id JOIN customers c ON c.id = o.customer_id
            LEFT JOIN order_addresses a ON a.order_id = o.id
        """
        unresolved = cur.execute(
            refund_queue + "WHERE r.status <> 'succeeded' ORDER BY r.created_at, r.id"
        ).fetchall()
        automatic = cur.execute(
            refund_queue + "WHERE r.source = 'late_charge' AND r.status = 'succeeded' "
            "ORDER BY r.updated_at DESC, r.id DESC LIMIT 10"
        ).fetchall()

    return {
        "open_requests": with_references(open_requests),
        "unresolved_refunds": with_references(unresolved),
        "recent_automatic_refunds": with_references(automatic),
    }
