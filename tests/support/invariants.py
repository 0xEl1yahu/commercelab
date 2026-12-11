"""Rules every valid CommerceLab database satisfies, whatever produced the data.

These span several rows or tables, so CHECK constraints can't enforce them.
Each query counts violating rows: 0 means the rule holds.

Run them after any test that changes stock, orders or payments, so the real
domain code (not just the seed) is shown to keep them.

coalesce(sum(...), 0) matters: sum() over zero rows is NULL, and `x <> NULL`
is never true, so without it an inventory row with no movements at all, or an
order with no items, would silently pass.
"""

import psycopg

INVARIANTS = {
    "order total equals sum of its items": """
        SELECT count(*) FROM orders o
        WHERE o.total <> (SELECT coalesce(sum(quantity * unit_price), 0)
                          FROM order_items i WHERE i.order_id = o.id)
    """,
    "on_hand equals sum of stock movements": """
        SELECT count(*) FROM inventory v
        WHERE v.on_hand <> (SELECT coalesce(sum(quantity_delta), 0)
                            FROM stock_movements m WHERE m.product_id = v.product_id)
    """,
    "reserved equals sum of active reservations": """
        SELECT count(*) FROM inventory v
        WHERE v.reserved <> (SELECT coalesce(sum(quantity), 0) FROM reservations r
                             WHERE r.product_id = v.product_id AND r.status = 'active')
    """,
    "refunds never exceed the payment": """
        SELECT count(*) FROM payments p
        WHERE (SELECT coalesce(sum(amount), 0) FROM refunds r WHERE r.payment_id = p.id)
              > p.amount
    """,
    "paid and fulfilled orders have exactly one successful payment": """
        SELECT count(*) FROM orders o
        WHERE o.status IN ('paid', 'fulfilled')
          AND (SELECT count(*) FROM payments p
               WHERE p.order_id = o.id AND p.status = 'succeeded') <> 1
    """,
    "pending and pre-payment cancelled orders have no order stock movements": """
        SELECT count(*) FROM orders o
        WHERE (o.status = 'pending' OR (o.status = 'cancelled' AND NOT EXISTS (
            SELECT 1 FROM reservations r WHERE r.order_id = o.id AND r.status = 'committed'
        ))) AND EXISTS (SELECT 1 FROM stock_movements m WHERE m.order_id = o.id)
    """,
    "paid cancellations reverse each sale once": """
        SELECT count(*) FROM reservations r JOIN orders o ON o.id = r.order_id
        WHERE o.status = 'cancelled' AND r.status = 'committed'
          AND (
              (SELECT count(*) FROM stock_movements m WHERE m.order_id = o.id
                AND m.product_id = r.product_id AND m.reason = 'return'
                AND m.quantity_delta = r.quantity) <> 1
              OR (SELECT coalesce(sum(quantity_delta), 0) FROM stock_movements m
                    WHERE m.order_id = o.id AND m.product_id = r.product_id) <> 0
          )
    """,
    "cancelled charges have full refund obligations": """
        SELECT count(*) FROM payments p JOIN orders o ON o.id = p.order_id
        WHERE o.status = 'cancelled' AND p.status = 'succeeded'
          AND p.amount <> (SELECT coalesce(sum(amount), 0) FROM refunds r WHERE r.payment_id = p.id)
    """,
    "approved requests have the proper outcome": """
        SELECT count(*) FROM order_requests q JOIN orders o ON o.id = q.order_id
        WHERE q.status = 'approved'
          AND (NOT EXISTS (SELECT 1 FROM refunds r WHERE r.request_id = q.id)
               OR (q.kind = 'cancel' AND o.status <> 'cancelled'))
    """,
    "request-backed refunds match the order and an approved request": """
        SELECT count(*) FROM refunds r JOIN payments p ON p.id = r.payment_id
        JOIN order_requests q ON q.id = r.request_id
        WHERE p.order_id <> q.order_id OR q.status <> 'approved'
    """,
}

# The two rules inventory.py alone is responsible for.
STOCK_INVARIANTS = (
    "on_hand equals sum of stock movements",
    "reserved equals sum of active reservations",
)


def violations(conn: psycopg.Connection, names=None) -> dict[str, int]:
    """Violation count per rule. Compare against {name: 0 ...} for a readable diff."""
    return {name: conn.execute(INVARIANTS[name]).fetchone()[0] for name in names or INVARIANTS}


def assert_all_hold(conn: psycopg.Connection) -> None:
    """Every rule holds: orders, payments and stock agree with each other."""
    result = violations(conn)
    assert result == {name: 0 for name in result}
