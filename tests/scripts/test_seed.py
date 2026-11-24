"""Tests for scripts/seed.py: reproducibility, safety and data invariants."""

import hashlib
import math
import re
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg
import pytest

from commercelab.config import settings
from scripts import catalogue_data, image_manifest, seed
from scripts.catalogue_content import ARM_LABELS, ARM_SKUS, CONTENT, LABELS
from tests.conftest import SEED_END_DATE as END_DATE
from tests.support.invariants import INVARIANTS, violations

LONDON = ZoneInfo("Europe/London")

TABLES = [
    "products", "customers", "orders", "order_items", "order_addresses", "inventory",
    "reservations", "stock_movements", "payments", "refunds",
    "categories", "collections", "collection_products", "product_images",
]
# images carries bytes, so it is compared on its keys.


def snapshot(conn: psycopg.Connection) -> dict[str, list[tuple]]:
    """Every row of every table, in a stable order (ORDER BY the whole row)."""
    rows = {t: conn.execute(f"SELECT * FROM {t} ORDER BY {t}").fetchall() for t in TABLES}
    rows["images"] = conn.execute("SELECT sha256 FROM images ORDER BY sha256").fetchall()
    return rows


# --- reproducibility -----------------------------------------------------------

def test_same_seed_and_end_date_generate_identical_data():
    assert seed.generate(42, END_DATE) == seed.generate(42, END_DATE)


def test_different_seed_generates_different_data():
    assert seed.generate(42, END_DATE) != seed.generate(7, END_DATE)


def test_different_end_date_shifts_history():
    a = seed.generate(42, END_DATE)[2]
    b = seed.generate(42, END_DATE - timedelta(days=1))[2]
    assert max(o["created_at"] for o in a["orders"]) > max(o["created_at"] for o in b["orders"])


def test_seeding_twice_writes_identical_tables(conn):
    seed.write(conn, *seed.generate(42, END_DATE))
    first = snapshot(conn)
    seed.write(conn, *seed.generate(42, END_DATE))  # TRUNCATE ... RESTART IDENTITY, then reload
    assert snapshot(conn) == first


def test_database_matches_the_plan(conn, seeded):
    products, customers, data = seeded
    planned = {"products": len(products), "customers": len(customers),
               **{t: len(data[t]) for t in TABLES if t in data}}
    assert planned["categories"] == 9
    actual = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}
    assert actual == planned


# --- the end date and the timeline -----------------------------------------------

def test_timeline_runs_ten_months_to_the_end_date_in_london():
    t = seed.timeline(END_DATE)
    assert t.start == datetime(2026, 1, 23, tzinfo=LONDON)
    assert t.end == datetime(2026, 11, 23, 23, 59, tzinfo=LONDON)
    assert t.catalogue_date < t.opening_stock_date < t.start < t.reprice_date < t.end
    assert all(d.tzinfo is UTC for d in t)


def test_timeline_clamps_a_missing_day_of_the_month():
    assert seed.timeline(date(2026, 12, 31)).start == datetime(2026, 2, 28, tzinfo=LONDON)


def test_default_end_date_is_yesterday_in_london():
    assert seed.default_end_date(datetime(2026, 11, 24, 0, 30, tzinfo=UTC)) == date(2026, 11, 23)
    # 00:30 BST on 2 July: already the next day in London.
    assert seed.default_end_date(datetime(2026, 7, 1, 23, 30, tzinfo=UTC)) == date(2026, 7, 1)


# --- a history that looks like a real shop's ---------------------------------------
# These run on the in-memory plan, generated once for the module.

@pytest.fixture(scope="module")
def plan():
    return seed.generate(42, END_DATE)


def london(when: datetime) -> datetime:
    return when.astimezone(LONDON)


def test_history_spans_ten_months_ending_on_end_date(plan):
    _, _, data = plan
    t = seed.timeline(END_DATE)
    times = [o["created_at"] for o in data["orders"]]
    assert all(t.start <= when <= t.end for when in times)
    assert london(min(times)).date() == t.start.astimezone(LONDON).date()
    assert london(max(times)).date() == END_DATE


def test_order_count_is_about_2500(plan):
    assert 2_200 <= len(plan[2]["orders"]) <= 2_800


def test_orders_are_numbered_in_time_order(plan):
    times = [o["created_at"] for o in plan[2]["orders"]]
    assert times == sorted(times)


def test_nights_are_quieter_than_evenings(plan):
    hours = Counter(london(o["created_at"]).hour for o in plan[2]["orders"])
    night = sum(hours[h] for h in range(1, 7))
    evening = sum(hours[h] for h in range(19, 23))
    assert night * 2 < evening


def test_weekends_are_busier_than_weekdays(plan):
    days = Counter(london(o["created_at"]).weekday() for o in plan[2]["orders"])
    assert min(days[5], days[6]) > max(days[d] for d in range(5))


def full_months(end_date: date) -> list[tuple[int, int]]:
    """The calendar months wholly inside the timeline, in order."""
    t = seed.timeline(end_date)
    first, last = t.start.astimezone(LONDON).date(), end_date
    months = []
    year, month = first.year, first.month
    while (year, month) <= (last.year, last.month):
        months.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    if first.day != 1:
        months = months[1:]
    if (last + timedelta(days=1)).month == last.month:
        months = months[:-1]
    return months


def test_later_months_sell_more_than_earlier_months(plan):
    per_month = Counter((london(o["created_at"]).year, london(o["created_at"]).month)
                        for o in plan[2]["orders"])
    months = full_months(END_DATE)
    assert len(months) >= 6
    early = sum(per_month[m] for m in months[:3])
    late = sum(per_month[m] for m in months[-3:])
    assert late >= early * 1.15


def test_customer_created_at_is_their_first_order(plan):
    _, customers, data = plan
    first_order: dict[int, datetime] = {}
    for order in data["orders"]:
        first_order.setdefault(order["customer_id"], order["created_at"])
    assert {c["id"]: c["created_at"] for c in customers} == first_order


def test_every_month_brings_new_customers(plan):
    _, customers, data = plan
    order_months = {london(o["created_at"]).strftime("%Y-%m") for o in data["orders"]}
    joined = Counter(london(c["created_at"]).strftime("%Y-%m") for c in customers)
    assert set(joined) == order_months
    assert all(joined[m] >= 20 for m in order_months)


def test_at_least_30_percent_of_customers_buy_once(plan):
    _, customers, data = plan
    per_customer = Counter(o["customer_id"] for o in data["orders"])
    once = sum(1 for c in customers if per_customer[c["id"]] == 1)
    assert once >= 0.30 * len(customers)
    # ...and a loyal minority buy often.
    assert max(per_customer.values()) >= 10


UK_POSTCODE = re.compile(r"^[A-Z]{1,2}[0-9][A-Z0-9]? [0-9][A-Z]{2}$")


def test_every_order_has_a_delivery_address(plan):
    _, customers, data = plan
    addresses = data["order_addresses"]
    assert [a["order_id"] for a in addresses] == [o["id"] for o in data["orders"]]
    names = {c["id"]: c["name"] for c in customers}
    homes = defaultdict(set)
    for order, address in zip(data["orders"], addresses, strict=True):
        assert address["country"] == "GB"
        assert UK_POSTCODE.match(address["postcode"]), address["postcode"]
        assert re.fullmatch(r"07700 900\d{3}", address["phone"]), address["phone"]
        assert address["line1"] and address["city"]
        assert address["name"] == names[order["customer_id"]]
        homes[order["customer_id"]].add((address["line1"], address["city"], address["postcode"]))
    assert all(len(home) == 1 for home in homes.values())  # a customer's home stays put
    assert len({a["city"] for a in addresses}) >= 15


def end_stock(plan) -> dict[str, int]:
    """Each product's available stock (on hand less reserved) at the end, by sku."""
    products, _, data = plan
    sku = {p["id"]: p["sku"] for p in products}
    return {sku[row["product_id"]]: row["on_hand"] - row["reserved"] for row in data["inventory"]}


def assert_end_stock_is_varied(plan):
    products, _, _ = plan
    ordinary = {p["sku"] for p in products if p["active"]} - seed.SCENARIO_SKUS
    available = [n for sku, n in end_stock(plan).items() if sku in ordinary]
    assert sum(1 for n in available if n == 0) >= 3
    assert sum(1 for n in available if 1 <= n <= 5) >= 5
    assert sum(1 for n in available if n > 150) >= 5


def test_end_stock_is_varied(plan):
    assert_end_stock_is_varied(plan)


# reset_db seeds with yesterday's date, so the variety must hold whatever the end date.
@pytest.mark.parametrize("end_date", [
    date(2026, 1, 15), date(2026, 3, 1), date(2026, 4, 20), date(2026, 6, 10),
    date(2026, 7, 31), date(2026, 9, 15), date(2026, 10, 30), date(2026, 12, 28),
])
def test_end_stock_is_varied_on_any_end_date(end_date):
    plan = seed.generate(42, end_date)
    assert_end_stock_is_varied(plan)
    stock = end_stock(plan)
    assert [stock[sku] for sku in seed.RUN_OUT_SKUS] == [0] * len(seed.RUN_OUT_SKUS)


def test_scenario_products_keep_their_stock(plan):
    stock = end_stock(plan)
    assert stock[seed.LIMITED_SKU] == 2
    assert stock[seed.SOLD_OUT_SKU] == 0
    assert [stock[sku] for sku in seed.LOW_STOCK_SKUS] == [4, 5]
    # The discontinued headset keeps the stock it had when it was withdrawn.
    assert 40 <= stock[seed.DISCONTINUED_SKU] <= 120


def test_run_out_products_have_no_restock_in_last_21_days(plan):
    products, _, data = plan
    assert len(seed.RUN_OUT_SKUS) >= 3
    assert not set(seed.RUN_OUT_SKUS) & seed.SCENARIO_SKUS
    run_out = {p["id"] for p in products if p["sku"] in seed.RUN_OUT_SKUS}
    assert len(run_out) == len(seed.RUN_OUT_SKUS)
    cutoff = seed.timeline(END_DATE).end - timedelta(days=21)
    late = [m for m in data["stock_movements"] if m["product_id"] in run_out
            and m["reason"] == "restock" and m["created_at"] >= cutoff]
    assert late == []
    # ...and they ran out by themselves.
    stock = end_stock(plan)
    assert [stock[sku] for sku in seed.RUN_OUT_SKUS] == [0] * len(seed.RUN_OUT_SKUS)


# The run-out products' last units are the edge case, and where they fall depends on
# the dates, so this checks several end dates rather than only the pinned one.
@pytest.mark.parametrize("days_earlier", [0, 3, 6, 9, 12, 15, 18, 21])
def test_no_sale_takes_stock_below_zero_or_orders_nothing(days_earlier):
    _, _, data = seed.generate(42, END_DATE - timedelta(days=days_earlier))
    assert all(item["quantity"] > 0 for item in data["order_items"])
    level = Counter()
    for move in sorted(data["stock_movements"], key=lambda m: m["created_at"]):
        level[move["product_id"]] += move["quantity_delta"]
        assert level[move["product_id"]] >= 0, move


def test_top_fifth_of_products_carry_over_40_percent_of_units(plan):
    units = Counter()
    for item in plan[2]["order_items"]:
        units[item["product_id"]] += item["quantity"]
    ranked = sorted(units.values(), reverse=True)
    top = ranked[:math.ceil(len(ranked) / 5)]
    assert sum(top) > 0.40 * sum(ranked)


# --- safety ----------------------------------------------------------------------

def test_refuses_to_run_outside_demo(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("seed connected to a database while APP_ENV=live")

    monkeypatch.setattr(settings, "app_env", "live")
    monkeypatch.setattr(seed.db, "connect", fail_if_called)

    with pytest.raises(SystemExit, match="Refusing to seed"):
        seed.main([])


# --- invariants the schema cannot enforce on its own ---------------------------
# The rules themselves live in tests/support/invariants.py, shared with domain tests.


@pytest.mark.parametrize("name", INVARIANTS)
def test_seeded_data_satisfies_invariant(conn, seeded, name):
    assert violations(conn, [name]) == {name: 0}


def test_items_ordered_after_the_reprice_use_the_current_price(conn, seeded):
    """Seed-specific: the seed reprices products on timeline(end_date).reprice_date."""
    stale = conn.execute("""
        SELECT count(*) FROM order_items i
        JOIN orders o ON o.id = i.order_id
        JOIN products p ON p.id = i.product_id
        WHERE o.created_at >= %s AND i.unit_price <> p.price
    """, [seed.timeline(END_DATE).reprice_date]).fetchone()[0]
    assert stale == 0


# --- scenario data other tests and exercises rely on ---------------------------

def test_repriced_products_keep_old_prices_in_history(conn, seeded):
    repriced = conn.execute("""
        SELECT count(DISTINCT p.id) FROM products p
        JOIN order_items i ON i.product_id = p.id
        WHERE i.unit_price < p.price
    """).fetchone()[0]
    assert repriced == seed.N_REPRICED


def test_limited_product_has_exactly_two_available(conn, seeded):
    on_hand, reserved = conn.execute("""
        SELECT v.on_hand, v.reserved FROM inventory v
        JOIN products p ON p.id = v.product_id WHERE p.sku = %s
    """, [seed.LIMITED_SKU]).fetchone()
    assert (on_hand, reserved) == (2, 0)


def test_every_order_state_is_represented(conn, seeded):
    statuses = {row[0] for row in conn.execute("SELECT DISTINCT status FROM orders")}
    payment_statuses = {row[0] for row in conn.execute("SELECT DISTINCT status FROM payments")}
    assert statuses == {"pending", "paid", "fulfilled", "cancelled"}
    assert {"succeeded", "failed", "unknown"} <= payment_statuses
    refund_reasons = {row[0] for row in conn.execute("SELECT DISTINCT reason FROM refunds")}
    assert {"order returned", "item returned", "goodwill"} <= refund_reasons


# --- catalogue content ----------------------------------------------------------

def _active(conn):
    return conn.execute("SELECT sku, category, brand FROM products WHERE active").fetchall()


def test_10_to_14_active_products_per_category_plus_one_discontinued(conn, seeded):
    rows = conn.execute(
        "SELECT category, count(*) FROM products WHERE active GROUP BY category").fetchall()
    assert len(rows) == 9 and all(10 <= n <= 14 for _, n in rows)
    total, active = conn.execute(
        "SELECT count(*), count(*) FILTER (WHERE active) FROM products").fetchone()
    assert total == len(catalogue_data.PRODUCTS) and active == total - 1


def test_every_category_has_at_least_two_active_brands(conn, seeded):
    rows = conn.execute("""SELECT category, count(DISTINCT brand) FROM products
                           WHERE active GROUP BY category""").fetchall()
    assert len(rows) == 9 and all(n >= 2 for _, n in rows)


def test_every_product_has_content(conn, seeded):
    rows = conn.execute("SELECT sku, category, description, specs, price FROM products").fetchall()
    assert len(rows) == len(catalogue_data.PRODUCTS)
    for sku, category, description, specs, price in rows:
        assert description.strip(), sku
        assert 3 <= len(specs) <= 6, sku
        labels = [s["label"] for s in specs]
        assert all(s["label"].strip() and s["value"].strip() for s in specs), sku
        allowed = ARM_LABELS if sku in ARM_SKUS else LABELS[category]
        assert set(labels) <= set(allowed), sku
        assert sku in CONTENT


def test_prices_are_in_range_and_spread_within_categories(conn, seeded):
    for category in LABELS:
        prices = {r[0] for r in conn.execute(
            "SELECT price FROM products WHERE category = %s", [category])}
        assert len(prices) >= 6, category
    low, high = conn.execute("SELECT min(price), max(price) FROM products").fetchone()
    # From a £6 cable to a £2,499 laptop, which a reprice could lift by 10%.
    assert low >= 5 and high <= 2_750
    # The seed reprices a few products by 10% after the content prices are set.
    for sku, expected in [(seed.catalogue_data.SPOTLIGHT_SKU, "119.00"),
                          (seed.LIMITED_SKU, "149.00"), (seed.SOLD_OUT_SKU, "64.00")]:
        got = conn.execute("SELECT price FROM products WHERE sku = %s", [sku]).fetchone()[0]
        assert str(got) == expected


def test_spotlight_tagline(conn, seeded):
    tagline = conn.execute("SELECT tagline FROM products WHERE sku = %s",
                           [catalogue_data.SPOTLIGHT_SKU]).fetchone()[0]
    assert tagline == "Quiet keys. Three devices. One cable."


def test_sold_out_product_has_nothing_on_hand(conn, seeded):
    on_hand, moves = conn.execute("""
        SELECT v.on_hand, (SELECT count(*) FROM stock_movements m WHERE m.product_id = v.product_id)
        FROM inventory v JOIN products p ON p.id = v.product_id WHERE p.sku = %s
    """, [seed.SOLD_OUT_SKU]).fetchone()
    assert (on_hand, moves) == (0, 0)


def test_low_stock_products_have_five_or_fewer(conn, seeded):
    rows = conn.execute("""
        SELECT p.sku, v.on_hand - v.reserved FROM inventory v
        JOIN products p ON p.id = v.product_id WHERE p.sku = ANY(%s)
    """, [list(seed.LOW_STOCK_SKUS)]).fetchall()
    assert dict(rows) == {seed.LOW_STOCK_SKUS[0]: 4, seed.LOW_STOCK_SKUS[1]: 5}


def test_scenario_products_are_never_ordered(conn, seeded):
    skus = [seed.LIMITED_SKU, seed.SOLD_OUT_SKU, *seed.LOW_STOCK_SKUS]
    n = conn.execute("SELECT count(*) FROM order_items WHERE sku = ANY(%s)", [skus]).fetchone()[0]
    assert n == 0


def test_discontinued_product_is_inactive(conn, seeded):
    active = conn.execute("SELECT active FROM products WHERE sku = %s",
                          [catalogue_data.DISCONTINUED_SKU]).fetchone()[0]
    assert active is False


def test_collections_only_contain_active_products(conn, seeded):
    n = conn.execute("""SELECT count(*) FROM collection_products cp
                        JOIN products p ON p.id = cp.product_id WHERE NOT p.active""").fetchone()[0]
    assert n == 0
    slugs = [r[0] for r in conn.execute("SELECT slug FROM collections ORDER BY position")]
    assert slugs == [c[0] for c in catalogue_data.COLLECTIONS]


def test_spotlight_has_exactly_one_product(conn, seeded):
    rows = conn.execute("""SELECT p.sku FROM collection_products cp
        JOIN collections c ON c.id = cp.collection_id JOIN products p ON p.id = cp.product_id
        WHERE c.slug = 'spotlight'""").fetchall()
    assert rows == [(catalogue_data.SPOTLIGHT_SKU,)]


def test_featured_includes_the_limited_product(conn, seeded):
    skus = {r[0] for r in conn.execute("""SELECT p.sku FROM collection_products cp
        JOIN collections c ON c.id = cp.collection_id JOIN products p ON p.id = cp.product_id
        WHERE c.slug = 'featured'""")}
    assert seed.LIMITED_SKU in skus


def test_order_items_carry_the_product_name_and_sku(conn, seeded):
    bad = conn.execute("""SELECT count(*) FROM order_items i JOIN products p ON p.id = i.product_id
                          WHERE i.product_name <> p.name OR i.sku <> p.sku""").fetchone()[0]
    assert bad == 0


def test_brands_are_the_invented_set(conn, seeded):
    brands = {r[0] for r in conn.execute("SELECT DISTINCT brand FROM products")}
    assert brands == set(catalogue_data.BRANDS)


def test_product_images_match_the_manifest(conn, seeded):
    manifest = image_manifest.load_manifest()
    rows = conn.execute("""SELECT p.slug, pi.position, pi.alt FROM product_images pi
                           JOIN products p ON p.id = pi.product_id
                           ORDER BY p.slug, pi.position""").fetchall()
    expected = sorted((slug, img.position, img.alt)
                      for slug, images in manifest.items() for img in images)
    assert rows == expected


def test_placeholder_image_keys_match_their_bytes(conn, seeded):
    for sha, data in conn.execute("SELECT sha256, data FROM images"):
        assert sha == hashlib.sha256(bytes(data)).hexdigest()
        assert bytes(data).startswith(b"placeholder:")
    orphans = conn.execute("""SELECT count(*) FROM product_images pi
        WHERE NOT EXISTS (SELECT 1 FROM images i WHERE i.sha256 = pi.image_sha256)""").fetchone()[0]
    assert orphans == 0


def test_real_image_bytes_keep_the_manifest_key(conn, monkeypatch):
    """With an image_bytes callable the manifest's key is kept as it is."""
    blob = b"\xff\xd8 a real jpeg, honest"
    sha = hashlib.sha256(blob).hexdigest()
    slug = catalogue_data.PRODUCTS[0][1]
    entry = image_manifest.ManifestImage(
        position=1, sha256=sha, content_type="image/jpeg", download_url="https://x/y.jpg",
        source_url="https://x/y", licence="Unsplash License", credit="A. Photographer",
        alt="alt text")
    monkeypatch.setattr(image_manifest, "load_manifest", lambda: {slug: [entry]})
    seed.write(conn, *seed.generate(42, END_DATE), image_bytes=lambda key: blob)
    assert conn.execute("SELECT sha256, data FROM images").fetchall() == [(sha, blob)]
    assert conn.execute("SELECT image_sha256 FROM product_images").fetchall() == [(sha,)]


def test_placeholder_keys_for_a_shared_photo(conn, monkeypatch):
    """Two products sharing one photo store it once, under the sha256 of its placeholder bytes."""
    def entry(sha, position=1):
        return image_manifest.ManifestImage(
            position=position, sha256=sha, content_type="image/jpeg",
            download_url="https://x/y.jpg", source_url="https://x/y",
            licence="Unsplash License", credit="A. Photographer", alt=f"alt {sha[:4]}")

    shared, other = "a" * 64, "b" * 64
    slugs = [p[1] for p in catalogue_data.PRODUCTS[:2]]
    manifest = {slugs[0]: [entry(shared), entry(other, 2)], slugs[1]: [entry(shared)]}
    monkeypatch.setattr(image_manifest, "load_manifest", lambda: manifest)

    seed.write(conn, *seed.generate(42, END_DATE))  # image_bytes=None: placeholder mode

    expected = {sha: hashlib.sha256(b"placeholder:" + sha.encode()).hexdigest()
                for sha in (shared, other)}
    stored = conn.execute("SELECT sha256, data FROM images").fetchall()
    assert len(stored) == 2
    for key, data in stored:
        assert bytes(data).startswith(b"placeholder:")
        assert key == hashlib.sha256(bytes(data)).hexdigest()
    assert {k for k, _ in stored} == set(expected.values())
    rows = conn.execute("""SELECT p.slug, pi.position, pi.image_sha256 FROM product_images pi
                           JOIN products p ON p.id = pi.product_id ORDER BY p.slug, pi.position""")
    assert rows.fetchall() == sorted([(slugs[0], 1, expected[shared]),
                                      (slugs[0], 2, expected[other]),
                                      (slugs[1], 1, expected[shared])])
