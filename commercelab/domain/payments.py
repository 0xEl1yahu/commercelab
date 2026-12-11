"""Payments: the provider adapter, a simulated provider, and the payments table.

THE PROVIDER IS AN ADAPTER
    Checkout talks to any object with a `charge()` method (PaymentProvider).
    The demo uses SimulatedProvider; a real provider later is one new class,
    with no change to orders.py.

IDEMPOTENT CHARGES
    charge() takes an idempotency key. Calling it again with the same key must
    not charge again, and must return the original outcome. Real providers
    (Stripe, Adyen) support exactly this. It is what makes it safe to retry a
    payment whose first attempt timed out: we re-ask instead of guessing.

TRANSPORT FAILURE IS NOT A DECLINE
    A provider that raises (timeout, connection reset) has told us nothing:
    the customer may or may not have been charged. Callers must record that as
    'unknown' and reconcile later, never as 'failed'.

Refund obligations are recorded before dispatch, with one stable row per refund.
"""

import hashlib
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

import psycopg
from psycopg.rows import dict_row

from commercelab.domain import requests

Outcome = Literal["succeeded", "failed"]


@dataclass(frozen=True)
class Charge:
    """A definite answer about a payment.

    reference is the provider's id for the charge. It is None only when we
    settle a payment the provider never received (an abandoned checkout).
    """

    outcome: Outcome
    reference: str | None


@dataclass(frozen=True)
class RefundOutcome:
    outcome: Outcome
    reference: str


class PaymentProvider(Protocol):
    def refund(self, *, charge_reference: str, idempotency_key: str, amount: Decimal) -> RefundOutcome:
        """Refund the given charge once per attempt key."""
        ...
    def charge(self, *, idempotency_key: str, amount: Decimal) -> Charge:
        """Charge once per key. Raises on transport failure (outcome unknown)."""
        ...

    def lookup(self, *, idempotency_key: str) -> Charge | None:
        """What happened to this key, WITHOUT charging. None: never charged.

        Reconciliation uses this, never charge(): re-sending charge() for an
        abandoned checkout would bill the customer long after they left.
        Raises on transport failure.
        """
        ...


class SimulatedProvider:
    """Demo provider. Charge receipts survive a process restart in PostgreSQL."""

    def __init__(self, *, conn: psycopg.Connection, decline_percent: int = 5):
        if not 0 <= decline_percent <= 100:
            raise ValueError("decline_percent must be between 0 and 100")
        self.conn = conn
        self.decline_percent = decline_percent

    def charge(self, *, idempotency_key: str, amount: Decimal) -> Charge:
        digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
        outcome = "failed" if int(digest[:8], 16) % 100 < self.decline_percent else "succeeded"
        payment_id = int(idempotency_key.removeprefix("commercelab-payment-"))
        row = self.conn.execute(
            "UPDATE payments SET simulated_charge_outcome = coalesce(simulated_charge_outcome, %s) "
            "WHERE id = %s AND amount = %s RETURNING simulated_charge_outcome",
            [outcome, payment_id, amount],
        ).fetchone()
        if row is None:
            raise ValueError("The payment does not match the simulated charge")
        return Charge(row[0], f"sim_{digest[:16]}")

    def lookup(self, *, idempotency_key: str) -> Charge | None:
        payment_id = int(idempotency_key.removeprefix("commercelab-payment-"))
        row = self.conn.execute(
            "SELECT simulated_charge_outcome, status, provider_reference FROM payments WHERE id = %s",
            [payment_id],
        ).fetchone()
        if row is None:
            return None
        outcome, status, reference = row
        if outcome is not None:
            digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
            return Charge(outcome, f"sim_{digest[:16]}")
        return Charge(status, reference) if status in ("succeeded", "failed") and reference else None

    def refund(self, *, charge_reference: str, idempotency_key: str, amount: Decimal) -> RefundOutcome:
        digest = hashlib.sha256(f"{charge_reference}:{idempotency_key}".encode()).hexdigest()
        return RefundOutcome("succeeded", f"sim_refund_{digest[:24]}")


# --- the payments table -------------------------------------------------------------

def create_pending(conn: psycopg.Connection, order_id: int, amount: Decimal) -> int:
    """Record that we intend to charge `amount`. Returns the payment id."""
    return conn.execute(
        "INSERT INTO payments (order_id, amount) VALUES (%s, %s) RETURNING id",
        [order_id, amount],
    ).fetchone()[0]


def open_payment(conn: psycopg.Connection, order_id: int) -> tuple[int, Decimal] | None:
    """The order's unsettled payment (pending or unknown) as (id, amount), if any."""
    return conn.execute(
        "SELECT id, amount FROM payments "
        "WHERE order_id = %s AND status IN ('pending', 'unknown') ORDER BY id DESC LIMIT 1",
        [order_id],
    ).fetchone()


def idempotency_key(payment_id: int) -> str:
    """The provider key for a payment: stable across every retry of that payment."""
    return f"commercelab-payment-{payment_id}"


def mark_unknown(conn: psycopg.Connection, payment_id: int) -> None:
    conn.execute(
        "UPDATE payments SET status = 'unknown', updated_at = now() "
        "WHERE id = %s AND status = 'pending'",
        [payment_id],
    )


def record_outcome(
    conn: psycopg.Connection, payment_id: int, outcome: Outcome, reference: str | None
) -> bool:
    """Settle an unsettled payment. Returns False if it was already settled.

    The status check is inside the UPDATE (the same pattern as inventory.reserve),
    so two concurrent retries can't both settle the same payment.
    """
    settled = conn.execute(
        "UPDATE payments SET status = %s, provider_reference = %s, updated_at = now() "
        "WHERE id = %s AND status IN ('pending', 'unknown') RETURNING id",
        [outcome, reference, payment_id],
    ).fetchone()
    return settled is not None


def record_late_success(conn: psycopg.Connection, payment_id: int, reference: str) -> Decimal | None:
    row = conn.execute(
        "UPDATE payments SET status = 'succeeded', provider_reference = %s, updated_at = now() "
        "WHERE id = %s AND status = 'failed' AND provider_reference IS NULL RETURNING amount",
        [reference, payment_id],
    ).fetchone()
    return row[0] if row else None


def lock_successful_payment(conn: psycopg.Connection, order_id: int) -> int:
    row = conn.execute(
        "SELECT id FROM payments WHERE order_id = %s AND status = 'succeeded' FOR UPDATE",
        [order_id],
    ).fetchone()
    if row is None:
        raise requests.Conflict("order_state", "This order has no successful charge")
    return row[0]


def create_pending_refund(
    conn: psycopg.Connection, *, payment_id: int, amount: Decimal, source: str,
    request_id: int | None = None, created_by: str | None = None, reason: str | None = None,
) -> dict:
    """Reserve an exact amount under the payment lock, in the lifecycle transaction."""
    if not amount.is_finite() or amount < Decimal("0.01") or amount.as_tuple().exponent < -2:
        raise requests.Invalid("Enter a positive amount in whole pennies")
    with conn.cursor(row_factory=dict_row) as cur:
        charge = cur.execute(
            "SELECT id, order_id, amount, provider_reference FROM payments "
            "WHERE id = %s AND status = 'succeeded' FOR UPDATE",
            [payment_id],
        ).fetchone()
        if charge is None or not charge["provider_reference"]:
            raise requests.Conflict("order_state", "This order has no refundable charge reference")
        if request_id is not None:
            link = cur.execute(
                "SELECT 1 FROM order_requests WHERE id = %s AND order_id = %s AND status = 'approved'",
                [request_id, charge["order_id"]],
            ).fetchone()
            if link is None:
                raise requests.NotFound("Approved request not found for this charge")
        allocated = conn.execute(
            "SELECT coalesce(sum(amount), 0) FROM refunds WHERE payment_id = %s", [payment_id]
        ).fetchone()[0]
        if amount > charge["amount"] - allocated:
            raise requests.Conflict("refund_balance_changed", "The refundable balance has changed")
        return cur.execute(
            "INSERT INTO refunds (payment_id, amount, source, request_id, created_by, reason) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING *",
            [payment_id, amount, source, request_id, created_by, reason],
        ).fetchone()


def read_refund(conn: psycopg.Connection, refund_id: int) -> dict:
    with conn.cursor(row_factory=dict_row) as cur:
        refund = cur.execute(
            "SELECT r.*, p.order_id, p.provider_reference AS charge_reference, q.decided_by AS approved_by "
            "FROM refunds r JOIN payments p ON p.id = r.payment_id "
            "LEFT JOIN order_requests q ON q.id = r.request_id WHERE r.id = %s",
            [refund_id],
        ).fetchone()
    if refund is None:
        raise requests.NotFound("Refund not found")
    return refund


def dispatch_refund(
    conn: psycopg.Connection, provider: PaymentProvider, *, refund_id: int, expected_attempt: int,
) -> dict:
    """Dispatch a committed obligation and settle only the matching attempt."""
    refund = read_refund(conn, refund_id)
    if refund["attempt_no"] != expected_attempt or refund["status"] not in ("pending", "unknown"):
        return refund
    if not refund["charge_reference"] or refund["source"] == "historical":
        raise requests.Conflict("order_state", "This refund has no dispatchable charge")
    try:
        outcome = provider.refund(
            charge_reference=refund["charge_reference"],
            idempotency_key=f"commercelab-refund-{refund_id}-{expected_attempt}",
            amount=refund["amount"],
        )
    except Exception:  # noqa: BLE001 - no definitive provider answer
        conn.execute(
            "UPDATE refunds SET status = 'unknown', updated_at = clock_timestamp() "
            "WHERE id = %s AND attempt_no = %s AND status = 'pending'",
            [refund_id, expected_attempt],
        )
    else:
        conn.execute(
            "UPDATE refunds SET status = %s, provider_reference = %s, updated_at = clock_timestamp() "
            "WHERE id = %s AND attempt_no = %s AND status IN ('pending', 'unknown')",
            [outcome.outcome, outcome.reference, refund_id, expected_attempt],
        )
    return read_refund(conn, refund_id)


def retry_refund(
    conn: psycopg.Connection, provider: PaymentProvider, *, refund_id: int, expected_attempt: int,
) -> dict:
    with conn.transaction():
        refund = read_refund(conn, refund_id)
        requests.lock_order(conn, refund["order_id"])
        lock_successful_payment(conn, refund["order_id"])
        if not refund["charge_reference"] or refund["source"] == "historical":
            raise requests.Conflict("order_state", "This refund has no dispatchable charge")
        advanced = conn.execute(
            "UPDATE refunds SET status = 'pending', attempt_no = attempt_no + 1, "
            "provider_reference = NULL, updated_at = clock_timestamp() "
            "WHERE id = %s AND attempt_no = %s AND status = 'failed' RETURNING attempt_no",
            [refund_id, expected_attempt],
        ).fetchone()
        if advanced is None:
            raise requests.Conflict("refund_attempt_changed", "The refund attempt has changed")
    return dispatch_refund(conn, provider, refund_id=refund_id, expected_attempt=advanced[0])


def refund_candidates(conn: psycopg.Connection) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT r.id, r.attempt_no, r.status FROM refunds r JOIN payments p ON p.id = r.payment_id "
            "WHERE r.status IN ('pending', 'unknown') AND r.source <> 'historical' "
            "AND p.status = 'succeeded' AND p.provider_reference IS NOT NULL ORDER BY r.id"
        ).fetchall()


def reconcile_refunds(conn: psycopg.Connection, provider: PaymentProvider) -> dict[int, str]:
    return {
        row["id"]: dispatch_refund(conn, provider, refund_id=row["id"],
                                  expected_attempt=row["attempt_no"])["status"]
        for row in refund_candidates(conn)
    }


def present_refund(refund: dict) -> dict:
    return {
        **refund,
        "customer_note": refund["reason"] if refund["source"] == "admin_cancel" else None,
        "can_retry": (refund["status"] == "failed" and refund["source"] != "historical"
                      and bool(refund["charge_reference"])),
    }
