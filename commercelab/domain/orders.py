"""Orders: checkout and the order lifecycle.

This module owns the ORDER rules and orchestrates the others:
  - an order is all-or-nothing: if any line can't be reserved, nothing is created
  - prices and costs come from the database at checkout, never from the client,
    and are frozen on the order items
  - a retried checkout (same idempotency key, same cart) returns the original
    order and never charges twice; the same key with a different cart is refused
  - lifecycle:  pending -> paid       (payment succeeded: reserved stock is sold)
                pending -> cancelled  (payment declined: reserved stock is released)
                pending stays pending (payment outcome unknown: stock stays held)

Stock rules belong to inventory.py; the payments table and provider to payments.py.

CHECKOUT IN THREE STEPS
  1. place_order: one transaction creates the order, its items, its delivery
     address, every reservation and a pending payment, then COMMITS.
  2. pay_order: calls the payment provider with NO transaction open. A remote
     call can take seconds; holding row locks that long would block every
     other checkout for the same products.
  3. pay_order, second transaction: records the outcome and settles the stock.

A crash between steps leaves a pending order with a pending payment. Retrying
the same checkout resumes at step 2, which is safe because the provider charges
at most once per payment key.
"""

import dataclasses
import hashlib
import json
from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal, NamedTuple

import psycopg
from psycopg.rows import dict_row

from commercelab.config import settings
from commercelab.data.db import read_snapshot
from commercelab.domain import customers, inventory, payments, requests
from commercelab.domain.customers import Contact, DeliveryAddress
from commercelab.domain.pricing import STANDARD_DELIVERY, vat_included


class OrderNotFound(Exception):
    """No order has this id (int, internal) or public token (str). The route gives 404."""

    def __init__(self, ref: int | str):
        if isinstance(ref, int):
            message = f"No order with id {ref}"
        else:
            message = f"No order {ref!r}"
        super().__init__(message)
        self.ref = ref


class CustomerNotFound(Exception):
    def __init__(self, customer_id: int):
        super().__init__(f"No customer with id {customer_id}")
        self.customer_id = customer_id


class ProductUnavailable(Exception):
    """One or more products don't exist or are no longer sold."""

    def __init__(self, product_ids: list[int]):
        super().__init__(f"Products not available: {product_ids}")
        self.product_ids = product_ids


class IdempotencyConflict(Exception):
    """The key was already used for a different checkout request."""

    def __init__(self, key: str):
        super().__init__(f"Idempotency key {key!r} was already used for a different request")
        self.key = key


class OrderStateError(Exception):
    """An order wasn't in the state a transition requires. Indicates a bug."""


class CheckoutResult(NamedTuple):
    order: dict
    created: bool  # False when this was a retry of an earlier checkout


def order_reference(order_id: int) -> str:
    """The reference a customer sees: CL- and the id padded to 5 digits (7 -> "CL-00007")."""
    return f"CL-{order_id:05d}"


# --- request normalisation ----------------------------------------------------------

def normalise_items(items: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """Merge repeated products and sort by product_id.

    Sorting gives a canonical form (so a retry with the lines in another order
    is the same request) and a consistent lock order when reserving (two
    checkouts locking the same products in opposite orders could deadlock).
    """
    merged: dict[int, int] = {}
    for product_id, quantity in items:
        if quantity <= 0:
            raise ValueError(f"quantity must be positive, got {quantity}")
        merged[product_id] = merged.get(product_id, 0) + quantity
    if not merged:
        raise ValueError("an order needs at least one item")
    return sorted(merged.items())


def request_hash(
    customer_id: int, lines: list[tuple[int, int]], address: DeliveryAddress
) -> str:
    """The fingerprint of a checkout request: who, what, and where it goes.

    The address is part of it, so a retry with the same key but a changed
    address is a conflict, not a silent return of the order going elsewhere.
    """
    body = {
        "customer_id": customer_id,
        "items": [list(line) for line in lines],
        "address": dataclasses.asdict(address),
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


# --- step 1: place the order -------------------------------------------------------

def _existing_order(conn: psycopg.Connection, key: str, fingerprint: str) -> int | None:
    row = conn.execute(
        "SELECT id, request_hash FROM orders WHERE idempotency_key = %s", [key]
    ).fetchone()
    if row is None:
        return None
    order_id, stored_fingerprint = row
    if stored_fingerprint != fingerprint:
        raise IdempotencyConflict(key)
    return order_id


def _current_prices(
    conn: psycopg.Connection, product_ids: list[int]
) -> dict[int, tuple[Decimal, Decimal, str, str]]:
    """(price, unit_cost, name, sku) per product: everything an order item snapshots."""
    rows = conn.execute(
        "SELECT id, price, unit_cost, name, sku FROM products WHERE id = ANY(%s) AND active",
        [product_ids],
    ).fetchall()
    prices = {product_id: (price, cost, name, sku) for product_id, price, cost, name, sku in rows}
    missing = [p for p in product_ids if p not in prices]
    if missing:
        raise ProductUnavailable(missing)
    return prices


def place_order(
    conn: psycopg.Connection,
    *,
    customer_id: int,
    items: Iterable[tuple[int, int]],
    address: DeliveryAddress,
    idempotency_key: str,
) -> tuple[int, bool]:
    """Create a pending order with its stock reserved and a pending payment.

    Returns (order_id, created). created is False for a retry, in which case
    nothing is written. Raises InsufficientStock (and creates nothing) if any
    line can't be reserved; the key stays unused, so the same checkout can be
    retried later.

    The stock is held for settings.reservation_hold_minutes; see reconcile().
    """
    lines = normalise_items(items)
    fingerprint = request_hash(customer_id, lines, address)
    hold = timedelta(minutes=settings.reservation_hold_minutes)

    with conn.transaction():
        # Fast path for retries. Checked before validation, so a retry still
        # gets its order back even if a product has since been discontinued.
        existing = _existing_order(conn, idempotency_key, fingerprint)
        if existing is not None:
            return existing, False

        if conn.execute("SELECT 1 FROM customers WHERE id = %s", [customer_id]).fetchone() is None:
            raise CustomerNotFound(customer_id)
        prices = _current_prices(conn, [product_id for product_id, _ in lines])
        total = sum((prices[p][0] * q for p, q in lines), Decimal("0.00"))
        if total <= 0:
            raise ValueError("order total must be positive")

        # Decide "first request or retry?" in one statement. If a concurrent
        # request with the same key is mid-checkout, this waits for it: if it
        # commits we get nothing back and return its order; if it rolls back,
        # this insert goes ahead.
        inserted = conn.execute(
            "INSERT INTO orders (customer_id, total, idempotency_key, request_hash) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
            [customer_id, total, idempotency_key, fingerprint],
        ).fetchone()
        if inserted is None:
            return _existing_order(conn, idempotency_key, fingerprint), False
        order_id = inserted[0]

        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO order_items "
                "(order_id, product_id, quantity, unit_price, unit_cost, product_name, sku) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                [(order_id, p, q, *prices[p]) for p, q in lines],
            )
        conn.execute(
            "INSERT INTO order_addresses "
            "(order_id, name, phone, company, vat_number, line1, line2, city, postcode, country) "
            "VALUES (%(order_id)s, %(name)s, %(phone)s, %(company)s, %(vat_number)s, "
            "%(line1)s, %(line2)s, %(city)s, %(postcode)s, %(country)s)",
            {"order_id": order_id, **dataclasses.asdict(address)},
        )
        for product_id, quantity in lines:  # already in product_id order
            inventory.reserve(conn, order_id, product_id, quantity, hold=hold)
        payments.create_pending(conn, order_id, total)

    return order_id, True


# --- steps 2 and 3: pay and settle -------------------------------------------------

def _transition(
    conn: psycopg.Connection, order_id: int, from_status: str, to_status: str,
) -> None:
    moved = conn.execute(
        "UPDATE orders SET status = %s, "
        "cancelled_at = CASE WHEN %s = 'cancelled' THEN clock_timestamp() ELSE NULL END "
        "WHERE id = %s AND status = %s RETURNING id",
        [to_status, to_status, order_id, from_status],
    ).fetchone()
    if moved is None:
        raise OrderStateError(f"Order {order_id} is not {from_status!r}; can't make it {to_status!r}")


def _settle(
    conn: psycopg.Connection, provider: payments.PaymentProvider, order_id: int,
    payment_id: int, charge: payments.Charge,
) -> str:
    """Settle a charge, creating a refund obligation for a confirmed late success."""
    with conn.transaction():
        status = requests.lock_order(conn, order_id)
        receipt = conn.execute(
            "SELECT simulated_charge_outcome FROM payments WHERE id = %s FOR UPDATE", [payment_id]
        ).fetchone()[0]
        if status == "cancelled" and charge.outcome == "succeeded" and charge.reference:
            amount = payments.record_late_success(conn, payment_id, charge.reference)
            if amount is None:
                return "unchanged"
            refund = payments.create_pending_refund(
                conn, payment_id=payment_id, amount=amount, source="late_charge",
            )
        elif status == "pending":
            if charge.reference is None and receipt is not None:
                # Lookup took place before the simulator wrote a durable receipt.
                return "unchanged"
            if not payments.record_outcome(conn, payment_id, charge.outcome, charge.reference):
                return "unchanged"
            reservation_ids = [row[0] for row in conn.execute(
                "SELECT id FROM reservations WHERE order_id = %s AND status = 'active' "
                "ORDER BY product_id", [order_id],
            )]
            if charge.outcome == "succeeded":
                _transition(conn, order_id, "pending", "paid")
                for reservation_id in reservation_ids:
                    inventory.convert_to_sale(conn, reservation_id)
                return "paid"
            _transition(conn, order_id, "pending", "cancelled")
            for reservation_id in reservation_ids:
                inventory.release(conn, reservation_id)
            return "cancelled"
        else:
            return "unchanged"

    payments.dispatch_refund(conn, provider, refund_id=refund["id"], expected_attempt=refund["attempt_no"])
    return "late_refund"


def pay_order(conn: psycopg.Connection, provider: payments.PaymentProvider, order_id: int) -> None:
    """Charge the order's open payment and settle it. A no-op if already settled.

    Must be called with no transaction open (see the module docstring).
    """
    open_payment = payments.open_payment(conn, order_id)
    if open_payment is None:
        return
    payment_id, amount = open_payment
    try:
        charge = provider.charge(idempotency_key=payments.idempotency_key(payment_id), amount=amount)
    # Deliberately broad: whatever went wrong talking to the provider, we don't
    # know whether the customer was charged. That is 'unknown', never 'failed'.
    except Exception:  # noqa: BLE001
        payments.mark_unknown(conn, payment_id)
        return
    _settle(conn, provider, order_id, payment_id, charge)


# --- reconciliation: orders left pending ---------------------------------------------
#
# An order stays pending when its payment outcome is unknown (the provider
# timed out) or was never requested (a crash after step 1), and the customer
# didn't retry. Its stock stays held. reconcile() is the job that resolves them.
#
# It asks the provider with lookup(), never charge(): charging an abandoned
# cart would bill a customer who has gone. Then:
#   provider has a definite answer -> settle accordingly (even after the hold
#                                     expired: if they paid, they get the order)
#   provider never saw the payment -> cancel and release, once the hold expires
#   provider unreachable           -> leave it; try again next run. Releasing
#                                     stock the customer may have paid for is
#                                     worse than holding it a little longer.
#
# A durable receipt can also reveal a successful charge after an expired hold.
# In that case settlement keeps stock released and records a refund obligation.
ReconcileResult = Literal["paid", "cancelled", "unchanged", "late_refund"]


class ReconcileCandidate(NamedTuple):
    order_id: int
    payment_id: int
    payment_status: str
    hold_expired: bool


def reconcile_candidates(
    conn: psycopg.Connection, *, as_of: datetime | None = None
) -> list[ReconcileCandidate]:
    """Pending orders worth asking the provider about.

    Includes unknown payments, expired holds and durable provider receipts
    that still need settlement. as_of defaults to the database's now(); tests pass a later time instead of
    waiting for real minutes to pass.
    """
    rows = conn.execute(
        """
        SELECT o.id, p.id, p.status,
               EXISTS (SELECT 1 FROM reservations r
                       WHERE r.order_id = o.id AND r.status = 'active'
                         AND r.expires_at <= coalesce(%(as_of)s, now())) AS hold_expired,
               p.simulated_charge_outcome
        FROM orders o
        JOIN payments p ON p.order_id = o.id
        WHERE (o.status = 'pending' AND p.status IN ('pending', 'unknown'))
           OR (o.status = 'cancelled' AND p.status = 'failed' AND p.provider_reference IS NULL
               AND p.simulated_charge_outcome = 'succeeded')
        ORDER BY o.id
        """,
        {"as_of": as_of},
    ).fetchall()
    return [
        ReconcileCandidate(*row[:4]) for row in rows if row[2] in ("unknown", "failed") or row[3] or row[4]
    ]


def reconcile(
    conn: psycopg.Connection,
    provider: payments.PaymentProvider,
    *,
    as_of: datetime | None = None,
) -> dict[int, ReconcileResult]:
    """Resolve pending orders. Returns what happened to each candidate, by order id.

    Safe to run repeatedly and concurrently with itself and with checkouts:
    every settlement goes through the status-checked UPDATE in record_outcome.
    """
    results: dict[int, ReconcileResult] = {}
    for candidate in reconcile_candidates(conn, as_of=as_of):
        key = payments.idempotency_key(candidate.payment_id)
        try:
            charge = provider.lookup(idempotency_key=key)
        # Deliberately broad, as in pay_order: no answer means no decision.
        except Exception:  # noqa: BLE001
            results[candidate.order_id] = "unchanged"
            continue

        if charge is None and not candidate.hold_expired:
            results[candidate.order_id] = "unchanged"  # still inside the hold
            continue
        if charge is None:
            charge = payments.Charge("failed", None)  # never charged; hold is over

        results[candidate.order_id] = _settle(conn, provider, candidate.order_id,
                                               candidate.payment_id, charge)
    return results


# --- checkout and reads -------------------------------------------------------------

def checkout(
    conn: psycopg.Connection,
    provider: payments.PaymentProvider,
    *,
    customer_id: int,
    items: Iterable[tuple[int, int]],
    address: DeliveryAddress,
    idempotency_key: str,
) -> CheckoutResult:
    """Place, pay and settle. Safe to call again with the same key, cart and address."""
    order_id, created = place_order(
        conn, customer_id=customer_id, items=items, address=address,
        idempotency_key=idempotency_key,
    )
    pay_order(conn, provider, order_id)  # resumes an interrupted or unknown payment
    return CheckoutResult(get_order(conn, order_id), created)


def guest_checkout(
    conn: psycopg.Connection,
    provider: payments.PaymentProvider,
    *,
    contact: Contact,
    address: DeliveryAddress,
    items: Iterable[tuple[int, int]],
    idempotency_key: str,
    auth_user_id: str | None = None,
) -> CheckoutResult:
    """Checkout as a guest or signed-in account: find or create the customer, then checkout.

    The order dict has the same shape as get_order_by_token's.

    The customer is committed on its own, before the order. So any refused
    checkout (not enough stock, an unknown or discontinued product, an
    idempotency conflict) can leave a customer row with no orders. That is
    harmless: the next checkout for that guest email or account reuses it.
    """
    customer_id = customers.find_or_create(conn, contact, auth_user_id=auth_user_id)
    return checkout(
        conn, provider, customer_id=customer_id, items=items, address=address,
        idempotency_key=idempotency_key,
    )


def _payment_outcome(
    status: str, payment_status: str | None, provider_reference: str | None, was_charged: bool
) -> str:
    if status == "fulfilled":
        return "paid"
    if status == "cancelled":
        if was_charged:
            return "cancelled_after_payment"
        if payment_status == "failed" and provider_reference:
            return "declined"
        return "unconfirmed"
    return status


def list_account_orders(
    conn: psycopg.Connection, *, auth_user_id: str, limit: int = 20, offset: int = 0
) -> dict:
    """Order history and last saved phone for a signed-in account.

    Reads a consistent snapshot. Returns an empty list (never 404) when the
    account has not placed an order yet.
    """
    from commercelab.data import db

    with db.read_snapshot(conn):
        customer = conn.execute(
            "SELECT id, phone FROM customers WHERE auth_user_id = %s", [auth_user_id]
        ).fetchone()
        if customer is None:
            return {"phone": None, "items": [], "total": 0, "limit": limit, "offset": offset}
        customer_id, phone = customer
        total = conn.execute(
            "SELECT count(*) FROM orders WHERE customer_id = %s", [customer_id]
        ).fetchone()[0]
        if limit == 0:
            return {"phone": phone, "items": [], "total": total, "limit": limit, "offset": offset}
        with conn.cursor(row_factory=dict_row) as cur:
            rows = cur.execute(
                "SELECT o.id, o.public_token AS token, o.status, o.total, o.created_at, "
                "       coalesce((SELECT sum(quantity) FROM order_items oi WHERE oi.order_id = o.id), 0) AS item_count, "
                "       p.status AS payment_status, p.provider_reference, "
                "       EXISTS (SELECT 1 FROM payments paid WHERE paid.order_id = o.id "
                "               AND paid.status = 'succeeded') AS was_charged "
                "FROM orders o "
                "LEFT JOIN LATERAL (SELECT status, provider_reference FROM payments WHERE order_id = o.id "
                "                   ORDER BY id DESC LIMIT 1) p ON true "
                "WHERE o.customer_id = %s "
                "ORDER BY o.created_at DESC, o.id DESC "
                "LIMIT %s OFFSET %s",
                [customer_id, limit, offset],
            ).fetchall()
    items = [
        {
            "reference": order_reference(row["id"]),
            "token": row["token"],
            "status": row["status"],
            "payment_outcome": _payment_outcome(
                row["status"], row["payment_status"], row["provider_reference"], row["was_charged"]
            ),
            "total": row["total"],
            "item_count": int(row["item_count"]),
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return {"phone": phone, "items": items, "total": total, "limit": limit, "offset": offset}


def get_order_by_token(conn: psycopg.Connection, token: str) -> dict:
    """An order by its public token, as the customer sees it. Raises OrderNotFound(token).

    The shape is every OrderOut field, plus the internal `id`.
    """
    row = conn.execute("SELECT id FROM orders WHERE public_token = %s", [token]).fetchone()
    if row is None:
        raise OrderNotFound(token)
    return get_order(conn, row[0])


def get_order(conn: psycopg.Connection, order_id: int) -> dict:
    """An order as the customer sees it: every OrderOut field, plus the internal `id`.

    Public HTTP response models filter internal fields. customer_name is the delivery address's
    name, or the customer's for an order with no address row.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        order = cur.execute(
            "SELECT o.id, o.public_token AS token, o.status, o.total, o.created_at, "
            "       coalesce(a.name, c.name) AS customer_name, "
            "       o.fulfilled_at, o.fulfilled_by, o.cancelled_at, o.customer_id, "
            "       p.status AS payment_status, p.provider_reference, "
            "       EXISTS (SELECT 1 FROM payments paid WHERE paid.order_id = o.id "
            "               AND paid.status = 'succeeded') AS was_charged "
            "FROM orders o "
            "JOIN customers c ON c.id = o.customer_id "
            "LEFT JOIN order_addresses a ON a.order_id = o.id "
            "LEFT JOIN LATERAL (SELECT status, provider_reference FROM payments WHERE order_id = o.id "
            "                   ORDER BY id DESC LIMIT 1) p ON true "
            "WHERE o.id = %s",
            [order_id],
        ).fetchone()
        if order is None:
            raise OrderNotFound(order_id)
        items = cur.execute(
            "SELECT product_id, sku, product_name, quantity, unit_price FROM order_items "
            "WHERE order_id = %s ORDER BY product_id",
            [order_id],
        ).fetchall()
        address = cur.execute(
            "SELECT name, phone, company, vat_number, line1, line2, city, postcode, country "
            "FROM order_addresses WHERE order_id = %s",
            [order_id],
        ).fetchone()

    for item in items:
        item["line_total"] = item["unit_price"] * item["quantity"]
    total = order["total"]
    outcome = _payment_outcome(
        order["status"], order["payment_status"], order["provider_reference"], order["was_charged"]
    )
    return {
        "id": order["id"],
        "reference": order_reference(order["id"]),
        "token": order["token"],
        "status": order["status"],
        "payment_status": order["payment_status"],
        "payment_outcome": outcome,
        "fulfilled_at": order["fulfilled_at"],
        "fulfilled_by": order["fulfilled_by"],
        "cancelled_at": order["cancelled_at"],
        "customer_number": order["customer_id"],
        "created_at": order["created_at"],
        "customer_name": order["customer_name"],
        "items": items,
        # Delivery is free, so the subtotal is the total; orders.total stays the
        # amount charged, equal to the sum of its items (a tested invariant).
        "subtotal": total,
        "delivery": STANDARD_DELIVERY,
        "total": total,
        "vat_included": vat_included(total),
        "address": address,
    }


def order_id_by_reference(reference: str) -> int:
    prefix, _, digits = reference.partition("-")
    if prefix != "CL" or not digits.isascii() or not digits.isdecimal() or len(digits) > 19:
        raise requests.NotFound("Order not found")
    order_id = int(digits)
    if not 0 < order_id <= 2**63 - 1 or order_reference(order_id) != reference:
        raise requests.NotFound("Order not found")
    return order_id


def fulfil(conn: psycopg.Connection, *, order_id: int, admin_id: str) -> None:
    with conn.transaction():
        status = requests.lock_order(conn, order_id)
        if status == "fulfilled":
            return
        if status != "paid":
            raise requests.Conflict("order_state", "Only a paid order can be sent")
        if requests.open_request_id(conn, order_id) is not None:
            raise requests.Conflict("request_open", "A cancellation request is open")
        conn.execute(
            "UPDATE orders SET status = 'fulfilled', fulfilled_at = clock_timestamp(), "
            "fulfilled_by = %s WHERE id = %s AND status = 'paid'",
            [admin_id, order_id],
        )


def _cancel_locked(
    conn: psycopg.Connection, *, order_id: int, payment_id: int, admin_id: str,
    note: str | None, request_id: int | None, now: datetime,
) -> dict:
    available, _ = requests.refund_capacity(conn, order_id)
    if request_id is not None:
        requests.record_approval(
            conn, request_id=request_id, admin_id=admin_id, note=note, decided_at=now,
        )
    refund = payments.create_pending_refund(
        conn, payment_id=payment_id, amount=available,
        source="request" if request_id is not None else "admin_cancel",
        request_id=request_id, created_by=None if request_id is not None else admin_id,
        reason=note if request_id is None else None,
    )
    conn.execute(
        "UPDATE orders SET status = 'cancelled', cancelled_at = %s WHERE id = %s AND status = 'paid'",
        [now, order_id],
    )
    inventory.return_to_stock(conn, order_id)
    return refund


def cancel_paid(
    conn: psycopg.Connection, provider: payments.PaymentProvider, *, order_id: int,
    admin_id: str, note: str | None, expected_request_id: int | None, as_of: datetime | None = None,
) -> dict:
    with conn.transaction():
        if requests.lock_order(conn, order_id) != "paid":
            raise requests.Conflict("order_state", "Only a paid, unsent order can be cancelled")
        payment_id = payments.lock_successful_payment(conn, order_id)
        request_id = requests.open_request_id(conn, order_id)
        if request_id != expected_request_id:
            raise requests.Conflict("request_changed", "The open cancellation request has changed")
        if request_id is not None:
            row, now = requests.lock_for_decision(
                conn, order_id=order_id, request_id=request_id, as_of=as_of,
            )
            if row["kind"] != "cancel":
                raise requests.Conflict("request_changed", "A cancellation request was expected")
        else:
            now = requests.decision_time(conn, as_of)
        refund = _cancel_locked(conn, order_id=order_id, payment_id=payment_id, admin_id=admin_id,
                                note=note, request_id=request_id, now=now)
    return payments.dispatch_refund(conn, provider, refund_id=refund["id"],
                                    expected_attempt=refund["attempt_no"])


def approve_request(
    conn: psycopg.Connection, provider: payments.PaymentProvider, *, request_id: int,
    admin_id: str, amount: Decimal | None, note: str | None, as_of: datetime | None = None,
) -> dict:
    with conn.transaction():
        order_id = requests.request_order_id(conn, request_id)
        status = requests.lock_order(conn, order_id)
        payment_id = payments.lock_successful_payment(conn, order_id)
        row, now = requests.lock_for_decision(conn, order_id=order_id, request_id=request_id, as_of=as_of)
        if row["kind"] == "cancel":
            if status != "paid":
                raise requests.Conflict("order_state", "Only a paid, unsent order can be cancelled")
            if amount is not None:
                raise requests.Invalid("Omit amount when approving a cancellation")
            refund = _cancel_locked(conn, order_id=order_id, payment_id=payment_id, admin_id=admin_id,
                                    note=note, request_id=request_id, now=now)
        else:
            if status != "fulfilled":
                raise requests.Conflict("order_state", "Only a sent order can be refunded this way")
            if amount is None:
                raise requests.Invalid("Enter the refund amount")
            requests.record_approval(
                conn, request_id=request_id, admin_id=admin_id, note=note, decided_at=now,
            )
            refund = payments.create_pending_refund(
                conn, payment_id=payment_id, amount=amount, source="request", request_id=request_id,
            )
    return payments.dispatch_refund(conn, provider, refund_id=refund["id"],
                                    expected_attempt=refund["attempt_no"])


def present_request(row: dict, now: datetime, refund: dict | None = None) -> dict:
    is_open = row["status"] == "open"
    ready = is_open and now >= row["undo_until"]
    return {
        **row, "can_withdraw": is_open and not ready, "can_approve": ready,
        "can_decline": ready, "refund": refund,
    }


HISTORY_LIMIT = 20


def _aftercare(conn: psycopg.Connection, order: dict) -> dict:
    order_id = order["id"]
    now = requests.decision_time(conn)
    with conn.cursor(row_factory=dict_row) as cur:
        request_rows = cur.execute(
            """
            WITH active AS (
                SELECT q.id FROM order_requests q LEFT JOIN refunds r ON r.request_id = q.id
                WHERE q.order_id = %(id)s AND (q.status = 'open' OR r.status <> 'succeeded')
            ), recent AS (
                SELECT id FROM order_requests WHERE order_id = %(id)s ORDER BY id DESC LIMIT %(limit)s
            )
            SELECT q.*
            FROM order_requests q LEFT JOIN recent ON q.id = recent.id
            WHERE recent.id IS NOT NULL OR q.id IN (SELECT id FROM active)
            ORDER BY q.id DESC
            """,
            {"id": order_id, "limit": HISTORY_LIMIT},
        ).fetchall()
        refund_rows = cur.execute(
            """
            WITH all_refunds AS (
                SELECT r.*, p.provider_reference AS charge_reference, q.decided_by AS approved_by
                FROM refunds r JOIN payments p ON p.id = r.payment_id
                LEFT JOIN order_requests q ON q.id = r.request_id WHERE p.order_id = %(id)s
            ), recent AS (
                SELECT id FROM all_refunds ORDER BY id DESC LIMIT %(limit)s
            )
            SELECT r.*, recent.id IS NOT NULL AS is_recent
            FROM all_refunds r LEFT JOIN recent ON r.id = recent.id
            WHERE recent.id IS NOT NULL OR r.status <> 'succeeded' OR r.request_id = ANY(%(links)s)
            ORDER BY r.id DESC
            """,
            {"id": order_id, "limit": HISTORY_LIMIT, "links": [q["id"] for q in request_rows]},
        ).fetchall()
        counts = conn.execute(
            "SELECT (SELECT count(*) FROM order_requests WHERE order_id = %(id)s), "
            "(SELECT count(*) FROM refunds r JOIN payments p ON p.id = r.payment_id WHERE p.order_id = %(id)s)",
            {"id": order_id},
        ).fetchone()
        charge = cur.execute(
            """
            SELECT p.amount, coalesce(sum(r.amount) FILTER (WHERE r.status = 'succeeded'), 0) AS refunded
            FROM payments p LEFT JOIN refunds r ON p.id = r.payment_id
            WHERE p.order_id = %s AND p.status = 'succeeded' GROUP BY p.id
            """,
            [order_id],
        ).fetchone()

    presented = {r["id"]: payments.present_refund(r) for r in refund_rows}
    linked = {r["request_id"]: presented[r["id"]] for r in refund_rows if r["request_id"] is not None}
    shown_refunds = [presented[r["id"]] for r in refund_rows if r["is_recent"] or r["status"] != "succeeded"]
    open_request = next((q for q in request_rows if q["status"] == "open"), None)
    available, unresolved = requests.refund_capacity(conn, order_id)
    return {
        **order,
        "as_of": now,
        "charged_amount": charge["amount"] if charge else None,
        "refunded_total": charge["refunded"].quantize(Decimal("0.01")) if charge else Decimal("0.00"),
        "refundable_amount": available,
        "requests": [present_request(q, now, linked.get(q["id"])) for q in request_rows],
        "refunds": shown_refunds,
        "has_more_requests": counts[0] > len(request_rows),
        "has_more_refunds": counts[1] > len(shown_refunds),
        "undo_minutes": settings.cancel_undo_minutes,
        "actions": {
            **requests.allowed_actions(order["status"], has_open_request=open_request is not None,
                                       unresolved_refund=unresolved, available=available),
            "can_fulfil": order["status"] == "paid" and open_request is None,
            "can_cancel": order["status"] == "paid" and (open_request is None or now >= open_request["undo_until"]),
            "open_cancellation_id": (
                open_request["id"] if open_request and open_request["kind"] == "cancel" else None
            ),
        },
    }


def get_customer_order(conn: psycopg.Connection, token: str) -> dict:
    with read_snapshot(conn):
        try:
            order = get_order_by_token(conn, token)
        except OrderNotFound as error:
            raise requests.NotFound("Order not found") from error
        return _aftercare(conn, order)


def get_admin_order(conn: psycopg.Connection, reference: str) -> dict:
    with read_snapshot(conn):
        return _aftercare(conn, get_order(conn, order_id_by_reference(reference)))


def present_saved_request(conn: psycopg.Connection, row: dict) -> dict:
    with read_snapshot(conn):
        refund_id = conn.execute("SELECT id FROM refunds WHERE request_id = %s", [row["id"]]).fetchone()
        refund = payments.present_refund(payments.read_refund(conn, refund_id[0])) if refund_id else None
        return present_request(row, requests.decision_time(conn), refund)
