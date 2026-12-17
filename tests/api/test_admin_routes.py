"""Tests for api/routes/admin.py: the dashboard snapshot and the live activity stream.

The verifier is a stub that accepts the token "good", so these tests are about
the routes, not about JWTs (tests/api/test_admin_auth.py covers those).
"""

import json
import time
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from commercelab.analytics.dashboard import DashboardCache
from commercelab.analytics.live import LISTENER_NAME, ActivityHub
from commercelab.api.admin_auth import AdminPrincipal, InvalidAdminToken, get_verifier
from commercelab.api.routes.admin import get_activity_hub, get_dashboard_cache
from commercelab.config import settings
from commercelab.main import app

GOOD = {"Authorization": "Bearer good"}
CUSTOMER = {"Authorization": "Bearer customer"}


class StubVerifier:
    """Accepts "good" (admin) and "customer" (customer) for principals expiring after ``lifetime``."""

    def __init__(self, lifetime: timedelta = timedelta(minutes=15)):
        self.lifetime = lifetime

    def verify(self, token: str) -> AdminPrincipal:
        if token == "good":
            return AdminPrincipal("admin-1", "admin", datetime.now(UTC) + self.lifetime)
        if token == "customer":
            return AdminPrincipal("cust-1", "customer", datetime.now(UTC) + self.lifetime)
        raise InvalidAdminToken("stub refuses")


@pytest.fixture
def hub():
    hub = ActivityHub()
    hub.version = 7
    return hub


@pytest.fixture
def admin_client(client, hub):
    """The shared `client`, with a stub verifier, a stub hub and a fresh cache."""
    cache = DashboardCache()
    app.dependency_overrides[get_verifier] = StubVerifier
    app.dependency_overrides[get_activity_hub] = lambda: hub
    app.dependency_overrides[get_dashboard_cache] = lambda: cache
    return client  # `client` clears every override when the test ends


@pytest.fixture
def stream_client(hub):
    """No database: the events route needs only the verifier and the hub."""
    app.dependency_overrides[get_verifier] = lambda: StubVerifier(timedelta(seconds=0.3))
    app.dependency_overrides[get_activity_hub] = lambda: hub
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


# --- GET /admin/dashboard -----------------------------------------------------------

def test_dashboard_requires_a_token(admin_client):
    assert admin_client.get("/admin/dashboard").status_code == 401
    bad = admin_client.get("/admin/dashboard", headers={"Authorization": "Bearer bad"})
    assert bad.status_code == 401


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/admin/dashboard", None),
        ("GET", "/admin/insights", None),
        ("GET", "/admin/events", None),
        ("GET", "/admin/orders/CL-00001", None),
        ("POST", "/admin/orders/CL-00001/fulfil", None),
        ("POST", "/admin/orders/CL-00001/cancel", {"note": "nope"}),
        ("POST", "/admin/requests/1/approve", {"note": "nope"}),
        ("POST", "/admin/requests/1/decline", {"note": "nope"}),
        ("POST", "/admin/refunds/1/retry", {"expected_attempt": 1}),
    ],
)
def test_customer_jwt_forbidden_on_every_admin_route(admin_client, method, path, body):
    res = admin_client.request(method, path, headers=CUSTOMER, json=body)
    assert res.status_code == 403
    assert res.json() == {"detail": "Admin access required"}
    assert "unit_cost" not in res.text
    assert "margin" not in res.text

    forged = admin_client.request(method, path, headers={"Authorization": "Bearer forged"}, json=body)
    assert forged.status_code == 401


def test_dashboard_returns_snapshot_for_seed(admin_client, seeded):
    response = admin_client.get("/admin/dashboard", headers=GOOD)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "generated_at", "data_version", "category", "range", "window_start", "window_end",
        "series_unit", "headline", "series", "categories", "stock", "payments", "latest_orders", "requests",
    }
    assert body["range"] == "30d" and body["category"] is None and body["data_version"] == 7
    assert body["series_unit"] == "day" and len(body["series"]) == 30
    assert len(body["categories"]) == 9
    assert 0 < len(body["latest_orders"]) <= 8
    assert set(body["headline"]) == {
        "revenue", "revenue_ex_vat", "orders", "average_order", "margin_percent",
    }
    assert isinstance(body["headline"]["revenue"]["current"], str)  # money is a string
    assert set(body["payments"]) == {
        "awaiting_fulfilment", "failure_rate_percent", "unknown_count", "unknown_amount",
        "refund_percent",
    }
    assert set(body["latest_orders"][0]) == {
        "reference", "placed_at", "status", "amount", "city", "lines",
    }


def test_dashboard_takes_a_category_and_a_range(admin_client, seeded):
    body = admin_client.get(
        "/admin/dashboard", params={"category": "mice", "range": "today"}, headers=GOOD
    ).json()
    assert (body["category"], body["range"], body["series_unit"]) == ("mice", "today", "hour")
    assert [c["slug"] for c in body["categories"] if c["selected"]] == ["mice"]


def test_unknown_category_or_range_is_422(admin_client, seeded):
    unknown = admin_client.get("/admin/dashboard", params={"category": "toasters"}, headers=GOOD)
    assert unknown.status_code == 422
    assert unknown.json() == {"detail": "Unknown category: toasters"}
    bad_range = admin_client.get("/admin/dashboard", params={"range": "1y"}, headers=GOOD)
    assert bad_range.status_code == 422


def test_no_personal_data_in_dashboard(admin_client, seeded):
    _, customers, data = seeded
    body = admin_client.get("/admin/dashboard", headers=GOOD).json()
    body.pop("requests")  # The staff work queue needs the order customer name.
    text = json.dumps(body)
    for customer in customers:
        assert customer["email"] not in text
        assert customer["name"] not in text
        assert customer["phone"] not in text
    for address in data["order_addresses"]:
        for field in ("name", "phone", "line1", "postcode"):
            assert address[field] not in text


def test_insights_returns_forecast_supply_chain_rfm_and_affinity_for_seed(admin_client, seeded):
    _, customers, _ = seeded
    res = admin_client.get("/admin/insights", params={"horizon": 30}, headers=GOOD)
    assert res.status_code == 200
    body = res.json()
    assert body["horizon_days"] == 30
    assert len(body["forecast"]["projections"]) == 30
    assert body["forecast"]["training_days"] > 0
    assert body["supply_chain"]["restock_sku_count"] >= 0
    assert body["supply_chain"]["overstock_sku_count"] >= 0
    assert len(body["rfm"]["segments"]) == 5
    assert body["rfm"]["total_customers"] > 0
    # Seed co-purchase bundle rules produce real affinity pairs with lift >= 1.5
    assert len(body["basket_affinity"]) >= 1
    assert any(pair["lift"] >= 1.5 for pair in body["basket_affinity"])
    # No customer PII in insights response
    text = json.dumps(body)
    for customer in customers[:25]:
        assert customer["email"] not in text

    assert admin_client.get("/admin/insights", params={"horizon": 7}, headers=GOOD).status_code == 422


def _schemas_reachable(schema: dict, keep) -> dict[str, dict]:
    """Every component schema reachable from the paths ``keep`` accepts, by name."""
    components = schema["components"]["schemas"]
    found: dict[str, dict] = {}

    def walk(node):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
                name = ref.rsplit("/", 1)[1]
                if name not in found:
                    found[name] = components[name]
                    walk(components[name])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for path, item in schema["paths"].items():
        if keep(path):
            walk(item)
    return found


def _admin_like_fields(schemas: dict[str, dict]) -> set[str]:
    return {
        f"{name}.{prop}"
        for name, body in schemas.items()
        for prop in body.get("properties", {})
        if "cost" in prop or "margin" in prop
    }


def test_public_routes_never_expose_admin_fields():
    schema = app.openapi()
    public = _schemas_reachable(schema, lambda path: not path.startswith("/admin"))
    assert _admin_like_fields(public) == set()
    assert not {name for name in public if name.endswith(("FigureOut", "DashboardOut"))}
    # The walk does find such fields where they belong, so the check above can fail.
    admin = _schemas_reachable(schema, lambda path: path.startswith("/admin"))
    assert "HeadlineOut.margin_percent" in _admin_like_fields(admin)


# --- GET /admin/events --------------------------------------------------------------

def test_events_requires_a_token(stream_client):
    assert stream_client.get("/admin/events").status_code == 401
    bad = stream_client.get("/admin/events", headers={"Authorization": "Bearer bad"})
    assert bad.status_code == 401


def test_events_stream_sends_current_version_first(stream_client):
    # The stub token expires after 0.3 s, which ends the stream (TestClient
    # reads a response to its end).
    response = stream_client.get("/admin/events", headers=GOOD)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.text.startswith("event: activity\ndata: 7\n\n")


# --- lifespan -----------------------------------------------------------------------

@pytest.mark.concurrency
def test_lifespan_starts_the_listener_and_shutdown_stops_it(committed_db, monkeypatch):
    monkeypatch.setattr(settings, "database_url", committed_db)  # never the dev db
    with TestClient(app):
        hub = app.state.activity
        assert isinstance(hub, ActivityHub)
        deadline = time.monotonic() + 5
        while hub.version < 1 and time.monotonic() < deadline:  # bumped on connect
            time.sleep(0.02)
        assert hub.version >= 1 and hub.connected
    # The client side closed at shutdown; the server backend may take a moment to exit.
    with psycopg.connect(committed_db, autocommit=True) as conn:
        deadline = time.monotonic() + 5
        while (listeners := _listeners(conn)) and time.monotonic() < deadline:
            time.sleep(0.02)
    assert listeners == 0


def _listeners(conn) -> int:
    return conn.execute(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE application_name = %s AND datname = current_database()",
        [LISTENER_NAME],
    ).fetchone()[0]


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/admin/orders/CL-00001"),
    ("POST", "/admin/orders/CL-00001/fulfil"),
    ("POST", "/admin/orders/CL-00001/cancel"),
    ("POST", "/admin/requests/1/approve"),
    ("POST", "/admin/requests/1/decline"),
    ("POST", "/admin/refunds/1/retry"),
])
def test_aftercare_routes_require_staff(admin_client, method, path):
    assert admin_client.request(method, path, json={}).status_code == 401


def test_staff_cannot_cancel_against_a_stale_request(admin_client, conn):
    from uuid import uuid4

    from commercelab.domain import orders, requests
    from tests.support.fakes import DELIVERY, ScriptedProvider, make_shop

    shop = make_shop(conn)
    order = orders.checkout(conn, ScriptedProvider(), customer_id=shop["customer"],
                            items=[(shop["mouse"], 1)], address=DELIVERY, idempotency_key="staff-cancel").order
    first, _ = requests.create(conn, token=order["token"], client_key=uuid4(), kind="cancel", reason=None)
    requests.withdraw(conn, token=order["token"], request_id=first["id"])
    second, _ = requests.create(conn, token=order["token"], client_key=uuid4(), kind="cancel", reason=None)
    response = admin_client.post(f"/admin/orders/{order['reference']}/cancel", headers=GOOD,
                                 json={"expected_request_id": first["id"]})
    assert response.status_code == 409 and response.json()["code"] == "request_changed"
    snapshot = admin_client.get(f"/admin/orders/{order['reference']}", headers=GOOD).json()
    assert snapshot["actions"]["open_cancellation_id"] == second["id"]
    assert "token" not in snapshot

    conn.execute(
        "UPDATE order_requests SET created_at = now() - interval '31 minutes', "
        "undo_until = now() - interval '1 minute' WHERE id = %s",
        [second["id"]],
    )
    approval = admin_client.post(f"/admin/requests/{second['id']}/approve", headers=GOOD, json={})
    assert approval.status_code == 200
    assert approval.json()["approved_by"] == "admin-1"
    staff = admin_client.get(f"/admin/orders/{order['reference']}", headers=GOOD).json()
    assert staff["refunds"][0]["approved_by"] == "admin-1"
    customer = admin_client.get(f"/orders/{order['token']}").json()
    assert "approved_by" not in customer["refunds"][0]
    assert "approved_by" not in customer["requests"][0]["refund"]
