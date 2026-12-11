from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from commercelab.domain import orders, payments, requests
from tests.support.fakes import DELIVERY, ScriptedProvider, make_shop


class RefundProvider(ScriptedProvider):
    refund_outcome = "succeeded"
    refund_calls = 0

    def refund(self, *, charge_reference, idempotency_key, amount):
        self.refund_calls += 1
        return payments.RefundOutcome(self.refund_outcome, f"refund-{idempotency_key}")


@pytest.fixture
def paid(conn):
    shop = make_shop(conn)
    provider = RefundProvider()
    order = orders.checkout(
        conn, provider, customer_id=shop["customer"], items=[(shop["mouse"], 2)],
        address=DELIVERY, idempotency_key="refund-test",
    ).order
    return order, provider


def test_retry_expected_attempt_is_single_use(conn, paid):
    order, provider = paid
    orders.fulfil(conn, order_id=order["id"], admin_id="staff")
    request, _ = requests.create(conn, token=order["token"], client_key=uuid4(),
                                 kind="refund", reason="Damaged")
    provider.refund_outcome = "failed"
    refund = orders.approve_request(conn, provider, request_id=request["id"], admin_id="staff",
                                    amount=Decimal("1.00"), note=None, as_of=request["undo_until"])
    latest = payments.retry_refund(conn, provider, refund_id=refund["id"], expected_attempt=1)
    assert latest["status"] == "failed" and latest["attempt_no"] == 2
    with pytest.raises(requests.Conflict, match="attempt"):
        payments.retry_refund(conn, provider, refund_id=refund["id"], expected_attempt=1)
    assert conn.execute("SELECT count(*) FROM refunds").fetchone()[0] == 1
    assert provider.refund_calls == 2


def test_paid_cancellation_returns_stock_once(conn, paid):
    order, provider = paid
    refund = orders.cancel_paid(conn, provider, order_id=order["id"], admin_id="staff",
                                note=None, expected_request_id=None)
    assert refund["amount"] == order["total"] and refund["status"] == "succeeded"
    with pytest.raises(requests.Conflict):
        orders.cancel_paid(conn, provider, order_id=order["id"], admin_id="staff",
                           note=None, expected_request_id=None)
    assert conn.execute("SELECT sum(quantity_delta) FROM stock_movements WHERE order_id = %s",
                        [order["id"]]).fetchone()[0] == 0


def test_reconcile_recovers_late_charge_after_lost_response(committed_db):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from commercelab.data import db
    from tests.support.invariants import assert_all_hold

    started, release = Event(), Event()

    class LoseResponse(payments.SimulatedProvider):
        def charge(self, *, idempotency_key, amount):
            started.set()
            assert release.wait(timeout=5)
            super().charge(idempotency_key=idempotency_key, amount=amount)
            raise TimeoutError("charge succeeded but the response was lost")

    with db.connect(committed_db) as checkout, db.connect(committed_db) as reconciler:
        shop = make_shop(checkout)
        order_id, _ = orders.place_order(
            checkout, customer_id=shop["customer"], address=DELIVERY,
            items=[(shop["mouse"], 1)], idempotency_key="late-test",
        )
        _, amount = payments.open_payment(checkout, order_id)
        with ThreadPoolExecutor(max_workers=1) as executor:
            pending = executor.submit(orders.pay_order, checkout, LoseResponse(conn=checkout, decline_percent=0),
                                      order_id)
            try:
                assert started.wait(timeout=5)
                orders.reconcile(reconciler, payments.SimulatedProvider(conn=reconciler),
                                 as_of=datetime.now(UTC) + timedelta(days=1))
                cancelled_at = reconciler.execute(
                    "SELECT cancelled_at FROM orders WHERE id = %s", [order_id]
                ).fetchone()[0]
                assert cancelled_at is not None
            finally:
                release.set()
            pending.result(timeout=5)

    with db.connect(committed_db) as restarted:
        provider = payments.SimulatedProvider(conn=restarted)
        assert orders.reconcile(restarted, provider) == {order_id: "late_refund"}
        assert orders.reconcile(restarted, provider) == {}
        assert restarted.execute(
            "SELECT status, cancelled_at FROM orders WHERE id = %s", [order_id]
        ).fetchone() == ("cancelled", cancelled_at)
        assert restarted.execute("SELECT status, amount, source FROM refunds").fetchall() == [
            ("succeeded", amount, "late_charge")
        ]
        assert_all_hold(restarted)


@pytest.mark.parametrize("lost_response", [False, True])
def test_cli_resumes_committed_refund_after_restart(committed_db, lost_response, monkeypatch):
    from psycopg.pq import TransactionStatus

    from commercelab.config import settings
    from commercelab.data import db
    from scripts import reconcile
    from tests.support.invariants import assert_all_hold

    class CrashingProvider(RefundProvider):
        def refund(self, *, charge_reference, idempotency_key, amount):
            assert writer.info.transaction_status == TransactionStatus.IDLE
            if lost_response:
                payments.SimulatedProvider(conn=writer).refund(
                    charge_reference=charge_reference, idempotency_key=idempotency_key, amount=amount,
                )
                raise TimeoutError("lost provider reply")
            raise KeyboardInterrupt  # stop after the committed intent, before dispatch

    with db.connect(committed_db) as writer:
        shop = make_shop(writer)
        provider = CrashingProvider()
        order = orders.checkout(
            writer, provider, customer_id=shop["customer"], items=[(shop["mouse"], 1)],
            address=DELIVERY, idempotency_key="refund-restart",
        ).order
        if lost_response:
            refund = orders.cancel_paid(writer, provider, order_id=order["id"], admin_id="staff",
                                        note=None, expected_request_id=None)
            assert refund["status"] == "unknown"
        else:
            with pytest.raises(KeyboardInterrupt):
                orders.cancel_paid(writer, provider, order_id=order["id"], admin_id="staff",
                                   note=None, expected_request_id=None)
            assert writer.execute("SELECT status FROM refunds").fetchone() == ("pending",)

    monkeypatch.setattr(settings, "database_url", committed_db)
    reconcile.main([])
    reconcile.main([])
    with db.connect(committed_db) as reader:
        assert reader.execute("SELECT status, attempt_no FROM refunds").fetchall() == [("succeeded", 1)]
        assert_all_hold(reader)


def test_two_retry_commands_cannot_advance_one_attempt(committed_db):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    from commercelab.data import db
    from tests.support.invariants import assert_all_hold

    with db.connect(committed_db) as holder, db.connect(committed_db) as contender, db.connect(committed_db) as observer:
        shop = make_shop(holder)
        provider = RefundProvider()
        provider.refund_outcome = "failed"
        order = orders.checkout(
            holder, provider, customer_id=shop["customer"], items=[(shop["mouse"], 1)],
            address=DELIVERY, idempotency_key="retry-race",
        ).order
        refund = orders.cancel_paid(holder, provider, order_id=order["id"], admin_id="staff",
                                    note=None, expected_request_id=None)
        with ThreadPoolExecutor(max_workers=1) as executor:
            with holder.transaction():
                requests.lock_order(holder, order["id"])
                future = executor.submit(payments.retry_refund, contender, provider,
                                         refund_id=refund["id"], expected_attempt=1)
                deadline = monotonic() + 5
                while monotonic() < deadline and not future.done():
                    if observer.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                                        [contender.info.backend_pid]).fetchone() == ("Lock",):
                        break
                else:
                    pytest.fail("The second retry did not wait for the order lock")
                payments.retry_refund(holder, provider, refund_id=refund["id"], expected_attempt=1)
            with pytest.raises(requests.Conflict, match="attempt"):
                future.result(timeout=5)
        assert provider.refund_calls == 2
        assert holder.execute("SELECT status, attempt_no FROM refunds").fetchall() == [("failed", 2)]
        assert_all_hold(holder)


def test_failed_refund_still_reserves_its_amount(conn, paid):
    order, provider = paid
    orders.fulfil(conn, order_id=order["id"], admin_id="staff")
    request, _ = requests.create(conn, token=order["token"], client_key=uuid4(),
                                 kind="refund", reason="Returned")
    provider.refund_outcome = "failed"
    refund = orders.approve_request(conn, provider, request_id=request["id"], admin_id="staff",
                                    amount=order["total"], note=None, as_of=request["undo_until"])
    assert refund["status"] == "failed"
    with conn.transaction(), pytest.raises(requests.Conflict, match="balance"):
        payments.create_pending_refund(conn, payment_id=refund["payment_id"],
                                       amount=Decimal("0.01"), source="historical")
    assert conn.execute("SELECT count(*) FROM refunds").fetchone() == (1,)
