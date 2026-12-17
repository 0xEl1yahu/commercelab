"""Tests for commercelab/data/db.sql: every constraint rejects what it should, and only that.

Each rejected case names the constraint expected to fire. Checking only that
"an error happened" is not enough: a row can fail for an unrelated reason
(e.g. a missing foreign key) and the test would still pass.
"""

import hashlib
import re

import pytest
from psycopg import errors


@pytest.fixture
def base(conn) -> dict[str, int]:
    """One valid row in each core table. Returns their ids for the statements below.

    Ids come from RETURNING, never hardcoded: rolled-back transactions don't
    reset identity sequences, so the first product is not always id 1.
    """
    def insert(sql: str, params: dict | None = None) -> int:
        return conn.execute(sql + " RETURNING id", params).fetchone()[0]

    ids = {}
    conn.execute("INSERT INTO categories (slug, title) VALUES ('kitchen', 'Kitchen')")
    ids["product_id"] = insert(
        "INSERT INTO products (sku, slug, name, brand, category, price, unit_cost) "
        "VALUES ('MUG', 'mug', 'Mug', 'Testco', 'kitchen', 8.50, 3.10)")
    ids["customer_id"] = insert(
        "INSERT INTO customers (name, email) VALUES ('Ann', 'Ann@x.com')")
    conn.execute("INSERT INTO inventory (product_id, on_hand) VALUES (%(product_id)s, 5)", ids)
    ids["order_id"] = insert(
        "INSERT INTO orders (customer_id, total, idempotency_key, request_hash) "
        "VALUES (%(customer_id)s, 17.00, 'k1', 'h1')", ids)
    conn.execute(
        "INSERT INTO order_items VALUES (%(order_id)s, %(product_id)s, 2, 8.50, 3.10, 'Mug', 'MUG')",
        ids)
    ids["payment_id"] = insert(
        "INSERT INTO payments (order_id, amount, status) "
        "VALUES (%(order_id)s, 17.00, 'succeeded')", ids)
    return ids


# Every statement uses at least one %(name)s placeholder, filled from `base`.

REJECTED = [
    # (test id, statement, expected error, expected constraint name)
    ("duplicate email, different case",
     ("INSERT INTO customers (name, email) "
     "SELECT 'A2', 'ann@X.COM' WHERE %(customer_id)s IS NOT NULL"),
     errors.UniqueViolation, "customers_guest_email_lower_idx"),
    ("negative price",
     "UPDATE products SET price = -1 WHERE id = %(product_id)s",
     errors.CheckViolation, "products_price_check"),
    ("negative unit cost",
     "UPDATE products SET unit_cost = -0.01 WHERE id = %(product_id)s",
     errors.CheckViolation, "products_unit_cost_check"),
    ("duplicate sku",  # a distinct slug, so the sku is what clashes
     ("INSERT INTO products (sku, slug, name, brand, category, price, unit_cost) "
     "SELECT sku, 'mug-copy', 'Copy', brand, category, price, unit_cost "
     "FROM products WHERE id = %(product_id)s"),
     errors.UniqueViolation, "products_sku_key"),
    ("invalid order status",
     "UPDATE orders SET status = 'shipped' WHERE id = %(order_id)s",
     errors.CheckViolation, "orders_status_valid"),
    ("retry with same idempotency key",
     ("INSERT INTO orders (customer_id, total, idempotency_key, request_hash) "
     "VALUES (%(customer_id)s, 1, 'k1', 'h1')"),
     errors.UniqueViolation, "orders_idempotency_key_key"),
    ("order for missing customer",
     ("INSERT INTO orders (customer_id, total, idempotency_key, request_hash) "
     "VALUES (%(customer_id)s + 1000, 1, 'k2', 'h')"),
     errors.ForeignKeyViolation, "orders_customer_id_fkey"),
    ("order item quantity 0",
     "UPDATE order_items SET quantity = 0 WHERE order_id = %(order_id)s",
     errors.CheckViolation, "order_items_quantity_check"),
    ("same product twice in one order",
     "INSERT INTO order_items VALUES (%(order_id)s, %(product_id)s, 1, 8.50, 3.10, 'Mug', 'MUG')",
     errors.UniqueViolation, "order_items_pkey"),
    ("stock below zero",
     "UPDATE inventory SET on_hand = -1 WHERE product_id = %(product_id)s",
     errors.CheckViolation, "inventory_on_hand_non_negative"),
    ("reserve more than on hand",
     "UPDATE inventory SET reserved = 6 WHERE product_id = %(product_id)s",
     errors.CheckViolation, "inventory_reserved_within_stock"),
    ("duplicate reservation for an order line",
     ("INSERT INTO reservations (order_id, product_id, quantity) "
     "VALUES (%(order_id)s, %(product_id)s, 2), (%(order_id)s, %(product_id)s, 1)"),
     errors.UniqueViolation, "reservations_order_product_unique"),
    ("invalid reservation status",
     ("INSERT INTO reservations (order_id, product_id, quantity, status) "
     "VALUES (%(order_id)s, %(product_id)s, 1, 'expired')"),
     errors.CheckViolation, "reservations_status_valid"),
    ("zero stock movement",
     ("INSERT INTO stock_movements (product_id, quantity_delta, reason) "
     "VALUES (%(product_id)s, 0, 'restock')"),
     errors.CheckViolation, "stock_movements_quantity_delta_check"),
    ("sale movement with no order",
     ("INSERT INTO stock_movements (product_id, quantity_delta, reason) "
     "VALUES (%(product_id)s, -2, 'sale')"),
     errors.CheckViolation, "stock_movements_sale_has_order"),
    ("second successful payment for an order",
     "INSERT INTO payments (order_id, amount, status) VALUES (%(order_id)s, 17.00, 'succeeded')",
     errors.UniqueViolation, "payments_one_success_per_order_idx"),
    ("zero payment amount",
     "INSERT INTO payments (order_id, amount) VALUES (%(order_id)s, 0)",
     errors.CheckViolation, "payments_amount_check"),
    ("invalid payment status",
     "UPDATE payments SET status = 'refunded' WHERE id = %(payment_id)s",
     errors.CheckViolation, "payments_status_valid"),
    ("zero refund",
     "INSERT INTO refunds (payment_id, amount) VALUES (%(payment_id)s, 0)",
     errors.CheckViolation, "refunds_amount_check"),
    # products is referenced by several tables; any of their foreign keys may fire first.
    ("delete product with order history",
     "DELETE FROM products WHERE id = %(product_id)s",
     errors.ForeignKeyViolation, None),
]

ACCEPTED = [
    ("two products in the same category",
     ("INSERT INTO products (sku, slug, name, brand, category, price, unit_cost) "
     "SELECT 'MUG-2', 'big-mug', 'Big mug', brand, category, 9.50, 3.40 "
     "FROM products WHERE id = %(product_id)s")),
    ("zero price",
     "UPDATE products SET price = 0 WHERE id = %(product_id)s"),
    ("reserve all stock on hand",
     "UPDATE inventory SET reserved = 5 WHERE product_id = %(product_id)s"),
    ("sale movement with an order",
     ("INSERT INTO stock_movements (product_id, quantity_delta, reason, order_id) "
     "VALUES (%(product_id)s, -2, 'sale', %(order_id)s)")),
    ("failed payment retry after a success",
     "INSERT INTO payments (order_id, amount, status) VALUES (%(order_id)s, 17.00, 'failed')"),
    ("payment with unknown outcome",
     "INSERT INTO payments (order_id, amount, status) VALUES (%(order_id)s, 17.00, 'unknown')"),
    ("partial refund",
     "INSERT INTO refunds (payment_id, amount) VALUES (%(payment_id)s, 5.00)"),
    ("deactivate a product with order history",
     "UPDATE products SET active = false WHERE id = %(product_id)s"),
]


@pytest.mark.parametrize(
    ("statement", "error", "constraint"),
    [pytest.param(sql, err, name, id=case) for case, sql, err, name in REJECTED],
)
def test_constraint_rejects(conn, base, statement, error, constraint):
    with pytest.raises(error) as raised:
        conn.execute(statement, base)
    if constraint is not None:
        assert raised.value.diag.constraint_name == constraint


@pytest.mark.parametrize(
    "statement", [pytest.param(sql, id=case) for case, sql in ACCEPTED]
)
def test_constraint_accepts(conn, base, statement):
    conn.execute(statement, base)  # raises, and fails the test, if any constraint fires


def test_new_rows_get_safe_defaults(conn, base):
    product = conn.execute(
        "SELECT active, created_at IS NOT NULL FROM products WHERE id = %(product_id)s", base
    ).fetchone()
    order_status = conn.execute(
        "SELECT status FROM orders WHERE id = %(order_id)s", base).fetchone()[0]
    reserved = conn.execute(
        "SELECT reserved FROM inventory WHERE product_id = %(product_id)s", base).fetchone()[0]
    assert product == (True, True)
    assert order_status == "pending"
    assert reserved == 0


def test_every_table_exists(conn):
    tables = {row[0] for row in conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'")}
    assert tables == {
        "categories", "products", "images", "product_images", "collections",
        "collection_products", "customers", "orders", "order_items", "order_addresses",
        "inventory", "reservations", "stock_movements", "payments", "refunds", "order_requests",
    }


def test_product_availability_view_is_on_hand_minus_reserved(conn, base):
    conn.execute("UPDATE inventory SET reserved = 3 WHERE product_id = %(product_id)s", base)
    row = conn.execute(
        "SELECT on_hand, reserved, available FROM product_availability "
        "WHERE product_id = %(product_id)s", base).fetchone()
    assert row == (5, 3, 2)


def test_money_columns_are_exact_numeric(conn):
    """Money must be NUMERIC(12,2), never float: 0.1 + 0.2 must equal 0.3 exactly."""
    money_columns = conn.execute("""
        SELECT table_name, column_name, data_type, numeric_precision, numeric_scale
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND column_name IN ('price', 'unit_cost', 'unit_price', 'total', 'amount')
    """).fetchall()
    assert len(money_columns) == 7
    for table, column, data_type, precision, scale in money_columns:
        assert (data_type, precision, scale) == ("numeric", 12, 2), f"{table}.{column}"


# --- storefront tables ------------------------------------------------------------------

def insert_product_row(conn, sku: str, slug: str, category: str = "kitchen") -> int:
    return conn.execute(
        "INSERT INTO products (sku, slug, name, brand, category, price, unit_cost) "
        "VALUES (%s, %s, 'Thing', 'Testco', %s, 1.00, 0.50) RETURNING id",
        [sku, slug, category],
    ).fetchone()[0]


@pytest.mark.parametrize(
    "slug",
    ["Mug", "big mug", "big_mug", "-mug", "mug-", "big--mug", "mug/2", ""],
)
def test_product_slug_must_be_url_safe(conn, base, slug):
    with pytest.raises(errors.CheckViolation) as raised:
        insert_product_row(conn, "SLUG-TEST", slug)
    assert raised.value.diag.constraint_name == "products_slug_check"


def test_product_slug_is_unique(conn, base):
    with pytest.raises(errors.UniqueViolation) as raised:
        insert_product_row(conn, "MUG-COPY", "mug")  # base's product has slug 'mug'
    assert raised.value.diag.constraint_name == "products_slug_key"


def test_product_category_must_exist(conn, base):
    with pytest.raises(errors.ForeignKeyViolation) as raised:
        insert_product_row(conn, "LAMP", "lamp", category="no-such-category")
    assert raised.value.diag.constraint_name == "products_category_fkey"


def test_specs_must_be_a_json_array(conn, base):
    specs = conn.execute(
        "SELECT specs FROM products WHERE id = %(product_id)s", base).fetchone()[0]
    assert specs == []  # the default
    with pytest.raises(errors.CheckViolation) as raised:
        conn.execute(
            "UPDATE products SET specs = '{\"Layout\": \"UK\"}' WHERE id = %(product_id)s", base)
    assert raised.value.diag.constraint_name == "products_specs_is_array"


def test_image_key_must_match_its_bytes(conn):
    with pytest.raises(errors.CheckViolation) as raised:
        conn.execute(
            "INSERT INTO images (sha256, content_type, data) VALUES (%s, 'image/jpeg', %s)",
            ["0" * 64, b"x"],
        )
    assert raised.value.diag.constraint_name == "images_key_matches_bytes"


def test_image_with_its_true_key_is_accepted(conn):
    key = hashlib.sha256(b"x").hexdigest()
    conn.execute(
        "INSERT INTO images (sha256, content_type, data) VALUES (%s, 'image/png', %s)",
        [key, b"x"],
    )
    assert conn.execute("SELECT data FROM images WHERE sha256 = %s", [key]).fetchone()[0] == b"x"


def test_image_content_type_is_restricted(conn):
    with pytest.raises(errors.CheckViolation) as raised:
        conn.execute(
            "INSERT INTO images (sha256, content_type, data) VALUES (%s, 'image/gif', %s)",
            [hashlib.sha256(b"x").hexdigest(), b"x"],
        )
    assert raised.value.diag.constraint_name == "images_content_type_check"


def test_orders_get_a_unique_public_token_by_default(conn, base):
    second_order = conn.execute(
        "INSERT INTO orders (customer_id, total, idempotency_key, request_hash) "
        "VALUES (%(customer_id)s, 1.00, 'k2', 'h2') RETURNING id", base).fetchone()[0]
    tokens = [conn.execute("SELECT public_token FROM orders WHERE id = %s", [order_id]).fetchone()[0]
              for order_id in (base["order_id"], second_order)]
    assert all(re.fullmatch(r"[0-9a-f]{32}", token) for token in tokens)
    assert tokens[0] != tokens[1]


def test_order_address_country_is_gb(conn, base):
    with pytest.raises(errors.CheckViolation) as raised:
        conn.execute(
            "INSERT INTO order_addresses (order_id, name, phone, line1, city, postcode, country) "
            "VALUES (%(order_id)s, 'Ann Lee', '07700 900000', '1 Rue', 'Paris', '75001', 'FR')",
            base,
        )
    assert raised.value.diag.constraint_name == "order_addresses_country_check"


@pytest.mark.parametrize("missing", ["product_name", "sku"])
def test_order_items_require_name_and_sku(conn, base, missing):
    second_product = insert_product_row(conn, "MUG-3", "mug-3")
    values = {"product_name": "Mug", "sku": "MUG-3"}
    values[missing] = None
    with pytest.raises(errors.NotNullViolation) as raised:
        conn.execute(
            "INSERT INTO order_items (order_id, product_id, quantity, unit_price, unit_cost, "
            "product_name, sku) VALUES (%s, %s, 1, 1.00, 0.50, %s, %s)",
            [base["order_id"], second_product, values["product_name"], values["sku"]],
        )
    assert raised.value.diag.column_name == missing


def test_auth_tables_exist(conn):
    rows = conn.execute("SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'auth' AND table_type = 'BASE TABLE'").fetchall()
    assert {r[0] for r in rows} == {"user", "session", "account", "verification", "jwks"}
    assert not conn.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' "
                            "AND table_name IN ('user', 'session', 'account', 'verification', 'jwks')").fetchone()


def test_user_has_username_column(conn):
    assert conn.execute("SELECT 1 FROM information_schema.columns "
                        "WHERE table_schema='auth' AND table_name='user' AND column_name='username'").fetchone()


def test_one_open_request_per_order(conn, base):
    conn.execute(
        "INSERT INTO order_requests (order_id, client_key, kind, undo_until) "
        "VALUES (%(order_id)s, gen_random_uuid(), 'cancel', now() + interval '30 minutes')",
        base,
    )
    with pytest.raises(errors.UniqueViolation, match="order_requests_one_open_idx"):
        conn.execute(
            "INSERT INTO order_requests (order_id, client_key, kind, undo_until) "
            "VALUES (%(order_id)s, gen_random_uuid(), 'cancel', now() + interval '30 minutes')",
            base,
        )


def test_one_refund_obligation_per_request(conn, base):
    request_id = conn.execute(
        "INSERT INTO order_requests (order_id, client_key, kind, undo_until) "
        "VALUES (%(order_id)s, gen_random_uuid(), 'cancel', now() + interval '30 minutes') "
        "RETURNING id",
        base,
    ).fetchone()[0]
    args = (base["payment_id"], request_id)
    insert = "INSERT INTO refunds (payment_id, request_id, amount, source) VALUES (%s, %s, 1, 'request')"
    conn.execute(insert, args)
    with pytest.raises(errors.UniqueViolation, match="refunds_request_id_key"):
        conn.execute(insert, args)


def test_aftercare_upgrade_preserves_legacy_shop_rows(conn, base):
    from pathlib import Path

    migration = (
        Path(__file__).resolve().parents[2] / "commercelab/data/2026-12-11-order-aftercare.sql"
    ).read_text()
    # The fixture owns rollback. Exercise the upgrade's statements inside that transaction.
    script = migration.split("BEGIN;", 1)[1].rsplit("COMMIT;", 1)[0]
    conn.execute("""
        DROP TABLE refunds, order_requests;
        ALTER TABLE orders DROP COLUMN fulfilled_at, DROP COLUMN fulfilled_by, DROP COLUMN cancelled_at;
        ALTER TABLE payments DROP COLUMN simulated_charge_outcome;
        CREATE TABLE refunds (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            payment_id BIGINT NOT NULL REFERENCES payments(id),
            amount NUMERIC(12,2) NOT NULL CHECK (amount > 0),
            status TEXT NOT NULL DEFAULT 'pending',
            reason TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT refunds_status_valid CHECK (status IN ('pending', 'succeeded', 'failed'))
        );
        CREATE INDEX refunds_payment_id_idx ON refunds (payment_id);
        INSERT INTO auth."user" (id, name, email, "emailVerified")
        VALUES ('staff-legacy', 'Legacy Staff', 'legacy-staff@example.invalid', true);
    """)
    conn.execute("UPDATE orders SET status = 'fulfilled' WHERE id = %(order_id)s", base)
    order_before = conn.execute(
        "SELECT id, public_token, status, total FROM orders ORDER BY id"
    ).fetchall()
    stock_before = conn.execute(
        "SELECT product_id, on_hand, reserved FROM inventory ORDER BY product_id"
    ).fetchall()
    refund_before = conn.execute(
        "INSERT INTO refunds (payment_id, amount, status, reason) "
        "VALUES (%(payment_id)s, 2.00, 'succeeded', 'Historical goodwill') "
        "RETURNING id, payment_id, amount, status, reason, created_at",
        base,
    ).fetchone()
    conn.execute(script)
    conn.execute(script)

    assert conn.execute("SELECT id, public_token, status, total FROM orders ORDER BY id").fetchall() == order_before
    assert conn.execute("SELECT fulfilled_at FROM orders").fetchall() == [(None,)]
    assert conn.execute(
        "SELECT product_id, on_hand, reserved FROM inventory ORDER BY product_id"
    ).fetchall() == stock_before
    assert conn.execute(
        "SELECT id, payment_id, amount, status, reason, created_at, source, request_id FROM refunds"
    ).fetchall() == [(*refund_before, "historical", None)]
    assert conn.execute("SELECT count(*) FROM order_requests").fetchone() == (0,)
    assert conn.execute('SELECT id, name FROM auth."user"').fetchall() == [("staff-legacy", "Legacy Staff")]
    assert conn.execute(
        "SELECT has_table_privilege('commercelab_api','order_requests','INSERT'), "
        "has_table_privilege('commercelab_auth','order_requests','SELECT')"
    ).fetchone() == (True, False)


def test_customer_account_and_guest_may_share_email(conn, base):
    # base already created guest Ann@x.com (auth_user_id IS NULL)
    acct_id = conn.execute(
        "INSERT INTO customers (name, email, auth_user_id) "
        "VALUES ('Ann Account', 'ann@x.com', 'auth-user-1') RETURNING id"
    ).fetchone()[0]
    assert acct_id != base["customer_id"]
    with pytest.raises(errors.UniqueViolation, match="customers_auth_user_id_idx"):
        conn.execute(
            "INSERT INTO customers (name, email, auth_user_id) "
            "VALUES ('Ann Dup', 'other@x.com', 'auth-user-1')"
        )


def test_auth_user_role_defaults_to_customer_and_checks_valid_values(conn):
    role = conn.execute(
        'INSERT INTO auth."user" (id, name, email, "emailVerified") '
        "VALUES ('cust-default', 'Cust', 'cust@example.com', false) RETURNING role"
    ).fetchone()[0]
    assert role == "customer"

    admin_role = conn.execute(
        'INSERT INTO auth."user" (id, name, email, "emailVerified", role) '
        "VALUES ('adm-1', 'Admin', 'adm@example.com', true, 'admin') RETURNING role"
    ).fetchone()[0]
    assert admin_role == "admin"

    with pytest.raises(errors.CheckViolation, match="user_role_valid"):
        conn.execute(
            'INSERT INTO auth."user" (id, name, email, "emailVerified", role) '
            "VALUES ('bad-1', 'Bad', 'bad@example.com', false, 'superuser')"
        )


def test_customer_accounts_upgrade_is_idempotent_and_preserves_roles(conn, base):
    from pathlib import Path

    migration = (
        Path(__file__).resolve().parents[2] / "commercelab/data/2026-12-17-customer-accounts.sql"
    ).read_text()
    script = migration.split("BEGIN;", 1)[1].rsplit("COMMIT;", 1)[0]
    conn.execute("""
        DROP INDEX customers_guest_email_lower_idx, customers_auth_user_id_idx;
        ALTER TABLE customers DROP COLUMN auth_user_id;
        CREATE UNIQUE INDEX customers_email_lower_idx ON customers (lower(email));
        ALTER TABLE auth."user" DROP COLUMN role;
        INSERT INTO auth."user" (id, name, email, "emailVerified")
        VALUES ('staff-legacy', 'Legacy Staff', 'legacy-staff@example.invalid', true);
    """)

    # First run: adds columns/indexes and promotes pre-existing staff rows to 'admin'.
    conn.execute(script)
    assert conn.execute('SELECT id, role FROM auth."user" ORDER BY id').fetchall() == [
        ("staff-legacy", "admin"),
    ]

    # A customer registers after the upgrade.
    conn.execute(
        'INSERT INTO auth."user" (id, name, email, "emailVerified") '
        "VALUES ('cust-new', 'New Customer', 'cust-new@example.invalid', false)"
    )

    # Second run: must be a no-op and NEVER promote customers to admin.
    conn.execute(script)
    assert conn.execute('SELECT id, role FROM auth."user" ORDER BY id').fetchall() == [
        ("cust-new", "customer"),
        ("staff-legacy", "admin"),
    ]
    # Guest and account rows can now coexist for the same email.
    conn.execute(
        "INSERT INTO customers (name, email, auth_user_id) "
        "VALUES ('Ann Account', 'ann@x.com', 'cust-new')"
    )


def test_product_lead_time_days_defaults_and_rejects_non_positive(conn, base):
    assert conn.execute(
        "SELECT lead_time_days FROM products WHERE id = %(product_id)s", base
    ).fetchone() == (7,)
    with pytest.raises(errors.CheckViolation, match="products_lead_time_days_check"):
        conn.execute(
            "UPDATE products SET lead_time_days = 0 WHERE id = %(product_id)s", base
        )


def test_product_lead_times_upgrade_is_idempotent(conn, base):
    from pathlib import Path

    migration = (
        Path(__file__).resolve().parents[2] / "commercelab/data/2026-12-17-product-lead-times.sql"
    ).read_text()
    script = migration.split("BEGIN;", 1)[1].rsplit("COMMIT;", 1)[0]
    conn.execute("ALTER TABLE products DROP COLUMN lead_time_days")

    conn.execute(script)
    assert conn.execute(
        "SELECT lead_time_days FROM products WHERE id = %(product_id)s", base
    ).fetchone() == (7,)
    # Custom override must survive a second run of the idempotent migration.
    conn.execute("UPDATE products SET lead_time_days = 19 WHERE id = %(product_id)s", base)
    conn.execute(script)
    assert conn.execute(
        "SELECT lead_time_days FROM products WHERE id = %(product_id)s", base
    ).fetchone() == (19,)
