"""shop_activity: committed changes to watched tables notify once per transaction.

Real commits are needed (NOTIFY is delivered at commit), so these use committed_db.
"""

import psycopg
import pytest

pytestmark = pytest.mark.concurrency

CHANNEL = "shop_activity"


@pytest.fixture
def listener(committed_db):
    with psycopg.connect(committed_db, autocommit=True) as conn:
        conn.execute(f"LISTEN {CHANNEL}")
        yield conn


def _seed_parents(conn) -> dict[str, int]:
    """Parent rows for the watched tables. Not itself under test."""
    conn.execute("INSERT INTO categories (slug, title) VALUES ('kitchen', 'Kitchen')")
    product_id = conn.execute(
        "INSERT INTO products (sku, slug, name, brand, category, price, unit_cost) "
        "VALUES ('MUG', 'mug', 'Mug', 'Testco', 'kitchen', 8.50, 3.10) RETURNING id").fetchone()[0]
    customer_id = conn.execute(
        "INSERT INTO customers (name, email) VALUES ('Ann', 'ann@x.com') RETURNING id").fetchone()[0]
    return {"product_id": product_id, "customer_id": customer_id}


def _write_everything(conn) -> None:
    ids = _seed_parents(conn)
    order_id = conn.execute(
        "INSERT INTO orders (customer_id, total, idempotency_key, request_hash) "
        "VALUES (%(customer_id)s, 8.50, 'k1', 'h1') RETURNING id", ids).fetchone()[0]
    conn.execute("UPDATE orders SET total = 9.00 WHERE id = %s", [order_id])


def test_committed_change_notifies_once(committed_db, listener):
    with psycopg.connect(committed_db) as writer:
        _write_everything(writer)
    assert len(list(listener.notifies(timeout=2, stop_after=5))) == 1


def test_rolled_back_change_does_not_notify(committed_db, listener):
    with psycopg.connect(committed_db) as writer:
        _write_everything(writer)
        writer.rollback()
    assert list(listener.notifies(timeout=1)) == []


# Statements that touch only the watched table, given the parent ids.
WATCHED = {
    "orders": ("INSERT INTO orders (customer_id, total, idempotency_key, request_hash) "
               "VALUES (%(customer_id)s, 8.50, 'k1', 'h1')"),
    "payments": ("INSERT INTO payments (order_id, amount, status) "
                 "VALUES (%(order_id)s, 8.50, 'failed')"),
    "order_requests": (
        "INSERT INTO order_requests (order_id, client_key, kind, undo_until) "
        "VALUES (%(order_id)s, gen_random_uuid(), 'cancel', now() + interval '30 minutes')"
    ),
    "refunds": "INSERT INTO refunds (payment_id, amount) VALUES (%(payment_id)s, 1.00)",
    "inventory": "INSERT INTO inventory (product_id, on_hand) VALUES (%(product_id)s, 5)",
}


@pytest.mark.parametrize("table", list(WATCHED))
def test_each_watched_table_notifies(committed_db, table):
    with psycopg.connect(committed_db, autocommit=True) as setup:
        ids = _seed_parents(setup)
        ids["order_id"] = setup.execute(
            "INSERT INTO orders (customer_id, total, idempotency_key, request_hash) "
            "VALUES (%(customer_id)s, 8.50, 'k0', 'h0') RETURNING id", ids).fetchone()[0]
        ids["payment_id"] = setup.execute(
            "INSERT INTO payments (order_id, amount, status) "
            "VALUES (%(order_id)s, 8.50, 'succeeded') RETURNING id", ids).fetchone()[0]
    with psycopg.connect(committed_db, autocommit=True) as listener:
        listener.execute(f"LISTEN {CHANNEL}")
        with psycopg.connect(committed_db, autocommit=True) as writer:
            writer.execute(WATCHED[table], ids)
        assert len(list(listener.notifies(timeout=2, stop_after=5))) == 1


def test_customers_table_does_not_notify(committed_db, listener):
    with psycopg.connect(committed_db, autocommit=True) as writer:
        writer.execute("INSERT INTO customers (name, email) VALUES ('Ann', 'ann@x.com')")
    assert list(listener.notifies(timeout=1)) == []
