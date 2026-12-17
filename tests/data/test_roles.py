"""The two least-privilege roles: FastAPI cannot read the auth schema, Better Auth cannot read the shop.

The `conn` fixture connects as the owner; each test drops to a restricted role with
SET LOCAL ROLE, which the fixture's outer rollback undoes.
"""

import pathlib
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from commercelab.data import db
from commercelab.domain import orders, requests
from commercelab.domain.customers import Contact
from tests.support.fakes import DELIVERY, ScriptedProvider, make_shop
from tests.support.invariants import assert_all_hold

ROLES_FILE = pathlib.Path(__file__).resolve().parents[2] / "commercelab" / "data" / "roles.sql"


def test_role_names_are_constants():
    assert (db.API_ROLE, db.AUTH_ROLE) == ("commercelab_api", "commercelab_auth")


def test_auth_role_cannot_read_shop_tables(conn):
    conn.execute("SET LOCAL ROLE commercelab_auth")
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute("SELECT 1 FROM orders")


@pytest.mark.parametrize("table", ["orders", "customers", "order_addresses", "products", "payments", "order_requests", "refunds"])
def test_auth_role_is_denied_every_shop_table(conn, table):
    conn.execute("SET LOCAL ROLE commercelab_auth")
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute(f"SELECT 1 FROM public.{table}")


@pytest.mark.parametrize("table", ['auth."user"', "auth.jwks", "auth.account", "auth.session"])
def test_api_role_cannot_read_auth_tables(conn, table):
    conn.execute("SET LOCAL ROLE commercelab_api")
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute(f"SELECT 1 FROM {table}")


def test_auth_role_finds_its_tables_unqualified(conn):
    conn.execute("SET LOCAL ROLE commercelab_auth")
    # SET LOCAL ROLE does not apply the role's search_path setting, so reconnect-style default is checked directly.
    conn.execute("SET LOCAL search_path = auth")
    assert conn.execute('SELECT count(*) FROM "user"').fetchone() == (0,)


def test_auth_role_default_search_path_is_auth(conn):
    row = conn.execute(
        "SELECT setconfig FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole "
        "WHERE r.rolname = 'commercelab_auth' AND s.setdatabase = 0"
    ).fetchone()
    assert row == (["search_path=auth"],)


def test_auth_role_can_write_its_tables(conn):
    conn.execute("SET LOCAL ROLE commercelab_auth")
    row = conn.execute(
        'INSERT INTO auth."user" (id, name, email, "emailVerified", role) '
        "VALUES ('u1', 'Admin', 'admin@example.com', false, 'admin') RETURNING id, role"
    ).fetchone()
    assert row == ("u1", "admin")


def test_api_role_can_checkout(conn):
    shop = make_shop(conn)
    conn.execute("SET LOCAL ROLE commercelab_api")
    result = orders.guest_checkout(
        conn, ScriptedProvider(),
        contact=Contact(email="ann@example.com", name="Ann Lee", phone="07700 900000"),
        address=DELIVERY, items=[(shop["mouse"], 1)], idempotency_key="roles-1",
    )
    assert result.order["status"] == "paid"
    request, created = requests.create(conn, token=result.order["token"], client_key=uuid4(),
                                       kind="cancel", reason=None)
    assert created and request["status"] == "open"
    conn.execute("RESET ROLE")
    assert_all_hold(conn)


@pytest.mark.parametrize("statement", ["TRUNCATE orders CASCADE", "DROP TABLE orders CASCADE"])
def test_api_role_cannot_ddl_or_truncate(conn, statement):
    conn.execute("SET LOCAL ROLE commercelab_api")
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute(statement)


def test_roles_sql_is_idempotent(database_url):
    with psycopg.connect(database_url, autocommit=True) as direct:
        direct.execute(ROLES_FILE.read_text())
        direct.execute(ROLES_FILE.read_text())


def test_roles_are_not_superusers(conn):
    rows = conn.execute(
        "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolcanlogin FROM pg_roles "
        "WHERE rolname IN ('commercelab_api', 'commercelab_auth') ORDER BY rolname"
    ).fetchall()
    assert rows == [("commercelab_api", False, False, False, True),
                    ("commercelab_auth", False, False, False, True)]
