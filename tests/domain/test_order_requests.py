from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from commercelab.domain import orders, requests
from tests.support.fakes import DELIVERY, ScriptedProvider, make_shop


@pytest.fixture
def paid(conn):
    shop = make_shop(conn)
    return orders.checkout(
        conn, ScriptedProvider(), customer_id=shop["customer"], items=[(shop["mouse"], 1)],
        address=DELIVERY, idempotency_key="aftercare-test",
    ).order


def test_request_replay_after_withdrawal(conn, paid):
    now = datetime.now(UTC)
    key = uuid4()
    request, _ = requests.create(conn, token=paid["token"], client_key=key, kind="cancel",
                              reason=None, as_of=now)
    requests.withdraw(conn, token=paid["token"], request_id=request["id"], as_of=now)
    again, created = requests.create(conn, token=paid["token"], client_key=key, kind="cancel",
                                     reason=None, as_of=now)
    assert again["id"] == request["id"] and again["status"] == "withdrawn"
    assert not created


def test_deadline_separates_withdrawal_from_decision(conn, paid):
    now = datetime.now(UTC)
    request, _ = requests.create(conn, token=paid["token"], client_key=uuid4(), kind="cancel",
                                 reason=None, as_of=now)
    with pytest.raises(requests.Conflict, match="window"):
        requests.withdraw(conn, token=paid["token"], request_id=request["id"],
                          as_of=request["undo_until"])
    result = requests.decline(conn, request_id=request["id"], admin_id="staff", note="Unable",
                             as_of=request["undo_until"] + timedelta(seconds=1))
    assert result["status"] == "declined"


def test_open_cancellation_blocks_fulfilment(conn, paid):
    requests.create(conn, token=paid["token"], client_key=uuid4(), kind="cancel", reason=None)
    with pytest.raises(requests.Conflict, match="open"):
        orders.fulfil(conn, order_id=paid["id"], admin_id="staff")


def test_withdraw_waiting_across_deadline_conflicts(committed_db):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    from commercelab.data import db

    with db.connect(committed_db) as holder, db.connect(committed_db) as contender, db.connect(committed_db) as observer:
        shop = make_shop(holder)
        order = orders.checkout(
            holder, ScriptedProvider(), customer_id=shop["customer"],
            items=[(shop["mouse"], 1)], address=DELIVERY, idempotency_key="deadline-test",
        ).order
        row, _ = requests.create(holder, token=order["token"], client_key=uuid4(), kind="cancel", reason=None)
        deadline = holder.execute(
            "UPDATE order_requests SET undo_until = clock_timestamp() + interval '1 second' "
            "WHERE id = %s RETURNING undo_until", [row["id"]]
        ).fetchone()[0]
        with ThreadPoolExecutor(max_workers=1) as executor:
            with holder.transaction():
                requests.lock_order(holder, order["id"])
                worker = executor.submit(requests.withdraw, contender, token=order["token"], request_id=row["id"])
                stop = monotonic() + 5
                while monotonic() < stop and not worker.done():
                    if observer.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                                        [contender.info.backend_pid]).fetchone() == ("Lock",):
                        break
                else:
                    pytest.fail("The withdrawal did not wait on the order lock")
                assert requests.decision_time(observer) < deadline
                while requests.decision_time(observer) < deadline:
                    assert monotonic() < stop
            with pytest.raises(requests.Conflict, match="window"):
                worker.result(timeout=5)


@pytest.mark.parametrize("first", ["request", "fulfil"])
def test_request_and_fulfil_serialize_on_the_order(committed_db, first):
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    from commercelab.data import db
    from tests.support.invariants import assert_all_hold

    with db.connect(committed_db) as holder, db.connect(committed_db) as contender, db.connect(committed_db) as observer:
        shop = make_shop(holder)
        order = orders.checkout(
            holder, ScriptedProvider(), customer_id=shop["customer"], items=[(shop["mouse"], 1)],
            address=DELIVERY, idempotency_key="fulfil-race",
        ).order

        def ask(conn):
            return requests.create(conn, token=order["token"], client_key=uuid4(), kind="cancel", reason=None)

        def send(conn):
            return orders.fulfil(conn, order_id=order["id"], admin_id="staff")

        winner, loser = (ask, send) if first == "request" else (send, ask)
        with ThreadPoolExecutor(max_workers=1) as executor:
            with holder.transaction():
                winner(holder)
                future = executor.submit(loser, contender)
                deadline = monotonic() + 5
                while monotonic() < deadline and not future.done():
                    if observer.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                                        [contender.info.backend_pid]).fetchone() == ("Lock",):
                        break
                else:
                    pytest.fail("The other operation did not wait for the order lock")
            with pytest.raises(requests.Conflict) as error:
                future.result(timeout=5)
        assert error.value.code == ("request_open" if first == "request" else "order_state")
        assert_all_hold(holder)
