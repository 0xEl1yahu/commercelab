"""Order-linked customer requests and their decision window."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from commercelab.config import settings

RequestKind = Literal["cancel", "refund"]


class NotFound(Exception):
    pass


class Conflict(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


class Invalid(Exception):
    pass


def decision_time(conn: psycopg.Connection, as_of: datetime | None = None) -> datetime:
    return as_of if as_of is not None else conn.execute("SELECT clock_timestamp()").fetchone()[0]


def lock_order(conn: psycopg.Connection, order_id: int) -> str:
    row = conn.execute("SELECT status FROM orders WHERE id = %s FOR UPDATE", [order_id]).fetchone()
    if row is None:
        raise NotFound("Order not found")
    return row[0]


def lock_order_by_token(conn: psycopg.Connection, token: str) -> tuple[int, str]:
    row = conn.execute(
        "SELECT id, status FROM orders WHERE public_token = %s FOR UPDATE", [token]
    ).fetchone()
    if row is None:
        raise NotFound("Order not found")
    return row


def request_order_id(conn: psycopg.Connection, request_id: int) -> int:
    row = conn.execute("SELECT order_id FROM order_requests WHERE id = %s", [request_id]).fetchone()
    if row is None:
        raise NotFound("Request not found")
    return row[0]


def locked_request(conn: psycopg.Connection, order_id: int, request_id: int) -> dict:
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "SELECT * FROM order_requests WHERE order_id = %s AND id = %s FOR UPDATE",
            [order_id, request_id],
        ).fetchone()
    if row is None:
        raise NotFound("Request not found")
    return row


def open_request_id(conn: psycopg.Connection, order_id: int) -> int | None:
    row = conn.execute(
        "SELECT id FROM order_requests WHERE order_id = %s AND status = 'open'", [order_id]
    ).fetchone()
    return row[0] if row else None


def refund_capacity(conn: psycopg.Connection, order_id: int) -> tuple[Decimal, bool]:
    row = conn.execute(
        """
        SELECT p.amount - coalesce(sum(r.amount), 0),
               coalesce(bool_or(r.status <> 'succeeded'), false)
        FROM payments p LEFT JOIN refunds r ON r.payment_id = p.id
        WHERE p.order_id = %s AND p.status = 'succeeded'
        GROUP BY p.id
        """,
        [order_id],
    ).fetchone()
    return row if row else (Decimal("0.00"), False)


def allowed_actions(
    status: str, *, has_open_request: bool, unresolved_refund: bool, available: Decimal
) -> dict[str, bool]:
    available_for_request = not has_open_request and not unresolved_refund
    return {
        "can_request_cancel": available_for_request and status == "paid",
        "can_request_refund": available_for_request and status == "fulfilled" and available > 0,
    }


def create(
    conn: psycopg.Connection, *, token: str, client_key: UUID, kind: RequestKind,
    reason: str | None, as_of: datetime | None = None,
) -> tuple[dict, bool]:
    reason = reason.strip() if reason is not None else None
    if kind not in ("cancel", "refund") or (kind == "refund" and not reason):
        raise Invalid("A refund request needs a reason")
    if reason is not None and not 1 <= len(reason) <= 1000:
        raise Invalid("A reason must be between 1 and 1000 characters")

    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        order_id, status = lock_order_by_token(conn, token)
        prior = cur.execute(
            "SELECT * FROM order_requests WHERE order_id = %s AND client_key = %s",
            [order_id, client_key],
        ).fetchone()
        if prior:
            if (prior["kind"], prior["reason"]) != (kind, reason):
                raise Conflict("idempotency_conflict", "This key was used for a different request")
            return prior, False

        open_id = open_request_id(conn, order_id)
        available, unresolved = refund_capacity(conn, order_id)
        actions = allowed_actions(status, has_open_request=open_id is not None,
                                  unresolved_refund=unresolved, available=available)
        if open_id is not None:
            raise Conflict("request_open", "This order already has an open request")
        if unresolved:
            raise Conflict("refund_in_progress", "This order has an unresolved refund")
        if not actions[f"can_request_{kind}"]:
            raise Conflict("order_state", "This order is not eligible for that request")

        now = decision_time(conn, as_of)
        row = cur.execute(
            "INSERT INTO order_requests (order_id, client_key, kind, reason, created_at, undo_until) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
            [order_id, client_key, kind, reason, now, now + timedelta(minutes=settings.cancel_undo_minutes)],
        ).fetchone()
        return row, True


def withdraw(
    conn: psycopg.Connection, *, token: str, request_id: int, as_of: datetime | None = None,
) -> dict:
    with conn.transaction():
        order_id, _ = lock_order_by_token(conn, token)
        row = locked_request(conn, order_id, request_id)
        if row["status"] == "withdrawn":
            return row
        if row["status"] != "open":
            raise Conflict("request_decided", "This request has already been decided")
        now = decision_time(conn, as_of)
        if now >= row["undo_until"]:
            raise Conflict("undo_window_closed", "The undo window has closed")
        return _record_decision(conn, request_id, "withdrawn", now)


def lock_for_decision(
    conn: psycopg.Connection, *, order_id: int, request_id: int, as_of: datetime | None,
) -> tuple[dict, datetime]:
    row = locked_request(conn, order_id, request_id)
    if row["status"] != "open":
        raise Conflict("request_decided", "This request has already been decided")
    now = decision_time(conn, as_of)
    if now < row["undo_until"]:
        raise Conflict("cooling_off", "This request is still cooling off")
    return row, now


def _record_decision(
    conn: psycopg.Connection, request_id: int, status: str, decided_at: datetime,
    admin_id: str | None = None, note: str | None = None,
) -> dict:
    note = (note.strip() or None) if note is not None else None
    if note is not None and len(note) > 500:
        raise Invalid("A note can have up to 500 characters")
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "UPDATE order_requests SET status = %s, decided_at = %s, decided_by = %s, admin_note = %s "
            "WHERE id = %s AND status = 'open' RETURNING *",
            [status, decided_at, admin_id, note, request_id],
        ).fetchone()


def record_approval(
    conn: psycopg.Connection, *, request_id: int, admin_id: str, note: str | None, decided_at: datetime,
) -> dict:
    return _record_decision(conn, request_id, "approved", decided_at, admin_id, note)


def decline(
    conn: psycopg.Connection, *, request_id: int, admin_id: str,
    note: str | None, as_of: datetime | None = None,
) -> dict:
    with conn.transaction():
        order_id = request_order_id(conn, request_id)
        lock_order(conn, order_id)
        _, now = lock_for_decision(conn, order_id=order_id, request_id=request_id, as_of=as_of)
        return _record_decision(conn, request_id, "declined", now, admin_id, note)
