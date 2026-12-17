"""Deterministic demo data for CommerceLab.

Run from the repo root, after commercelab/data/db.sql has created the schema:

    uv run python -m scripts.seed                          # seed 42, ending yesterday
    uv run python -m scripts.seed --end-date 2026-11-23    # a fixed end date
    uv run python -m scripts.seed --seed 7                 # a different dataset

Same (seed, end date) -> identical rows: every random choice comes from one
seeded RNG and every timestamp is computed from the end date. Only the default
end date (yesterday in London) reads the clock.

It wipes all tables first and refuses to run unless APP_ENV=demo.

What it simulates (the ten months up to the end date, 23:59 London):
  - a shop's order history, shaped by the PATTERNS below: quiet nights, busy
    lunchtimes and evenings, heavier weekends, steady growth with a
    November-December lift, a few products carrying most of the units
  - customers who join with their first order; many buy once, a loyal minority
    buy often; every order has a UK delivery address (the customer's home)
  - a catalogue with a mid-period price rise on a few products, so old order
    items carry the old price (the "product repriced" invariant)
  - orders in every lifecycle state, each with reservations, payments and
    stock movements that are consistent with that state
  - occasional failed payment attempts before a success, a few 'unknown'
    payments on recent orders, and partial/full refunds on old orders
  - stock that varies by product: each one's profile (deep, standard, lean, slow)
    sets its opening stock and restocks, and a few products are not restocked in
    the last weeks, so they sell out by themselves
  - one limited product (catalogue_data.LIMITED_SKU) with exactly 2 in stock,
    two low-stock products and one sold-out product, for the design exercise

Product identity (sku, slug, name, brand, category) comes from
scripts/catalogue_data.py; price, copy and specs from scripts/catalogue_content.py;
photos from scripts/image_manifest.json.
"""

import argparse
import calendar
import dataclasses
import hashlib
import math
import random
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from commercelab.config import settings
from commercelab.data import db
from commercelab.domain.customers import DeliveryAddress
from commercelab.domain.orders import request_hash
from scripts import catalogue_data, image_manifest
from scripts.catalogue_content import CONTENT, STOCK_PROFILE
from scripts.catalogue_data import (
    DISCONTINUED_SKU,
    LIMITED_SKU,
    LOW_STOCK_SKUS,
    SOLD_OUT_SKU,
)

# --- PATTERNS: every weight that shapes the order history ---------------------------
# Orders on a London day: a Poisson draw with mean
#   BASE_PER_DAY * GROWTH ** months_since_start * WEEKDAY[weekday] * SEASON.get(month, 1)
# Seed 42 ending 2026-11-23 gives 2,540 orders from 1,016 customers.
BASE_PER_DAY = 6.3
GROWTH = 1.04                                    # about 4% more orders each month
WEEKDAY = (0.90, 0.88, 0.92, 0.96, 1.04, 1.32, 1.24)   # Monday .. Sunday
SEASON = {11: 1.25, 12: 1.45}                    # the November-December lift
HOUR = (                                         # London hour of day, 00 .. 23
    1.0, 0.4, 0.2, 0.15, 0.15, 0.25, 0.6, 1.5, 2.5, 3.0, 3.5, 4.0,
    5.0, 4.8, 3.6, 3.2, 3.2, 3.6, 4.4, 5.6, 6.2, 6.0, 4.6, 2.4,
)
POPULARITY_EXPONENT = 0.8      # product weight = 1 / rank ** this, over the ranking below
# The ranking runs through the stock profiles in this order (best sellers first),
# shuffled within each profile. The RUN_OUT_SKUS lead the whole ranking.
POPULARITY_ORDER = ("deep", "lean", "standard", "slow")
LINES = {1: 50, 2: 30, 3: 15, 4: 5}              # distinct products per order
QUANTITY = {1: 70, 2: 22, 3: 8}                  # units per line
BUNDLE_ATTACH_PROBABILITY = 0.70                 # chance an anchor SKU pulls a companion into a multi-line order
BUNDLE_AFFINITIES: dict[str, tuple[str, ...]] = {
    "AS-U27-SLV": ("LM-BEAM-BLK", "TS-ARM1-BLK"),
    "HD-QUILL-GRY": ("HD-REST-GRY", "HD-FELT-GRY"),
    "TS-T75-GRY": ("HD-REST-GRY", "KS-P5-BLK"),
    "VD-P14-GRY": ("CD-D12-GRY", "TS-LS1-SLV"),
    "FN-L14-GRY": ("MR-T4-GRY", "KS-GLIDE-BLU"),
    "WD-P3-BLK": ("WD-INK3-CMY",),
    "WD-L1-WHT": ("WD-TNR1-BLK",),
    "VD-KEYS-SLV": ("VD-MOUSE-SLV",),
}
CATEGORY_LEAD_TIME_DAYS: dict[str, int] = {
    "cables": 5, "mice": 5, "keyboards": 5,
    "desk": 7, "audio": 7, "networking": 7,
    "printers": 10, "monitors": 14, "laptops": 14,
}
P_NEW = 0.4                    # chance an order comes from a new customer
P_ONE_TIME = 0.45              # new customers who never come back (loyalty 0)
LOYALTY_ALPHA = 1.5            # everyone else: loyalty = rng.paretovariate(LOYALTY_ALPHA),
LOYALTY_CAP = 8.0              # capped here, so no one customer places hundreds of orders
RECENCY_DAYS = 60              # repeat weight = loyalty * exp(-days since last order / this)

# Stock, by each product's profile (catalogue_content.STOCK_PROFILE):
#   profile: (opening stock range, restock batch range, restock trigger)
# A sale that would leave fewer than `trigger` available first books one batch.
STOCK_PROFILES = {
    "deep": ((180, 320), (150, 250), 60),       # never below 60
    "standard": ((40, 120), (50, 150), 10),
    "lean": ((8, 20), (3, 8), 1),               # a few at a time, restocked before the last one goes
    "slow": ((6, 14), (4, 10), 0),
}
# Products not restocked in the last RUN_OUT_DAYS, so they sell out by themselves.
# They are the shop's four best sellers (see popularity()) but stocked lean, so
# they enter those weeks with at most 8 (the largest lean batch) against the
# dozens they would sell in that time: they run out on any end date.
RUN_OUT_DAYS = 21
RUN_OUT_SKUS = ("WD-INK2-CMY", "LM-C1-BLK", "MR-H2-BLK", "CD-H7-GRY")

PENNY = Decimal("0.01")
LONDON = ZoneInfo("Europe/London")

HISTORY_MONTHS = 10
REPRICE_AFTER_MONTHS = 6
N_REPRICED = 5

# Products the simulation never orders, so their stock stays as the scenarios need.
UNORDERED_SKUS = {LIMITED_SKU, SOLD_OUT_SKU, *LOW_STOCK_SKUS}
# Opening stock for the low-stock products, in LOW_STOCK_SKUS order.
LOW_STOCK_OPENING = (4, 5)
# Products whose stock or price a scenario depends on: never repriced.
SCENARIO_SKUS = {catalogue_data.SPOTLIGHT_SKU, LIMITED_SKU, *LOW_STOCK_SKUS, SOLD_OUT_SKU,
                 DISCONTINUED_SKU}


FIRST_NAMES = [
    "Ava", "Ben", "Chloe", "Dev", "Ella", "Finn", "Grace", "Hari", "Isla", "Jack",
    "Kira", "Leo", "Maya", "Noah", "Olivia", "Priya", "Quinn", "Ravi", "Sofia", "Tom",
]
LAST_NAMES = [
    "Adams", "Begum", "Clarke", "Davies", "Evans", "Fraser", "Green", "Hughes",
    "Iqbal", "Jones", "Khan", "Lewis", "Morgan", "Nash", "Owen", "Patel",
]
# (city, postcode area, weight): where customers live, roughly by population.
CITIES = [
    ("London", "SE", 14), ("London", "N", 10), ("London", "E", 8), ("Birmingham", "B", 7),
    ("Manchester", "M", 7), ("Leeds", "LS", 5), ("Glasgow", "G", 5), ("Liverpool", "L", 4),
    ("Bristol", "BS", 4), ("Sheffield", "S", 4), ("Edinburgh", "EH", 4), ("Cardiff", "CF", 3),
    ("Leicester", "LE", 3), ("Nottingham", "NG", 3), ("Newcastle upon Tyne", "NE", 3),
    ("Brighton", "BN", 2), ("Southampton", "SO", 2), ("Belfast", "BT", 2), ("Oxford", "OX", 2),
    ("Cambridge", "CB", 2), ("York", "YO", 1), ("Norwich", "NR", 1), ("Exeter", "EX", 1),
    ("Aberdeen", "AB", 1), ("Bath", "BA", 1), ("Swansea", "SA", 1),
]
STREET_NAMES = [
    "Alder", "Bramble", "Copper", "Dovecote", "Elm", "Fennel", "Granary", "Harbour", "Ivy",
    "Juniper", "Kiln", "Linden", "Maltings", "Netherfield", "Orchard", "Pippin", "Quarry",
    "Rowan", "Saddler", "Tannery", "Upland", "Vine", "Weaver", "Yew",
]
STREET_KINDS = ["Street", "Road", "Lane", "Avenue", "Close", "Way", "Terrace", "Grove"]
# The second half of a UK postcode never uses C, I, K, M, O or V.
INWARD_LETTERS = "ABDEFGHJLNPQRSTUWXYZ"


class Timeline(NamedTuple):
    """The simulated period. Every field is an aware UTC datetime."""

    start: datetime              # London midnight, HISTORY_MONTHS before the end date
    end: datetime                # the end date, 23:59 London: the simulated "now"
    catalogue_date: datetime     # products created
    opening_stock_date: datetime
    reprice_date: datetime       # a few products' prices rise from here


def add_months(day: date, months: int) -> date:
    """The same day of the month, `months` later (or earlier), clamped to the month's end."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def london_midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=LONDON).astimezone(UTC)


def timeline(end_date: date) -> Timeline:
    first_day = add_months(end_date, -HISTORY_MONTHS)
    start = london_midnight(first_day)
    return Timeline(
        start=start,
        end=datetime.combine(end_date, time(23, 59), tzinfo=LONDON).astimezone(UTC),
        catalogue_date=start - timedelta(days=31),
        opening_stock_date=start - timedelta(days=17),
        reprice_date=london_midnight(add_months(first_day, REPRICE_AFTER_MONTHS)),
    )


def default_end_date(now: datetime | None = None) -> date:
    """Yesterday, in London."""
    now = now or datetime.now(UTC)
    return now.astimezone(LONDON).date() - timedelta(days=1)


def money(value) -> Decimal:
    """Round to pence, half up: the single rounding rule for all seeded money."""
    return Decimal(value).quantize(PENNY, rounding=ROUND_HALF_UP)


# --- catalogue -------------------------------------------------------------------

def build_categories() -> list[dict]:
    return [
        {"slug": slug, "title": title, "description": description, "position": position}
        for position, (slug, title, description) in enumerate(catalogue_data.CATEGORIES, start=1)
    ]


def build_products(rng: random.Random, t: Timeline) -> list[dict]:
    products = []
    for product_id, (sku, slug, name, brand, category) in enumerate(
        catalogue_data.PRODUCTS, start=1
    ):
        content = CONTENT[sku]
        products.append({
            "id": product_id, "sku": sku, "slug": slug, "name": name, "brand": brand,
            "category": category, "tagline": content["tagline"],
            "description": content["description"], "specs": content["specs"],
            "price": money(content["price"]), "unit_cost": money(content["unit_cost"]),
            "lead_time_days": CATEGORY_LEAD_TIME_DAYS.get(category, 7),
            # Discontinued: deactivated, never deleted.
            "active": sku != DISCONTINUED_SKU,
            # The limited product is the newest, so it leads "featured" (newest first).
            "created_at": t.end - timedelta(days=1) if sku == LIMITED_SKU else t.catalogue_date,
            "price_before_reprice": None,
        })

    # A 10% price rise on a few products from t.reprice_date. products.price holds
    # the current price; earlier order items keep the old one. The new price is
    # rounded to whole pounds, like every catalogue price, so a shopper sees
    # £384.00 rather than an odd-looking £383.90.
    repriceable = [p for p in products if p["sku"] not in SCENARIO_SKUS]
    for product in rng.sample(repriceable, N_REPRICED):
        product["price_before_reprice"] = product["price"]
        raised = (product["price"] * Decimal("1.10")).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        product["price"] = money(raised)
    return products


def price_at(product: dict, when: datetime, reprice_date: datetime) -> Decimal:
    if product["price_before_reprice"] is not None and when < reprice_date:
        return product["price_before_reprice"]
    return product["price"]


def build_collections(products: list[dict]) -> tuple[list[dict], list[dict]]:
    ids = {p["sku"]: p["id"] for p in products}
    collections, links = [], []
    for position, (slug, title, description, skus) in enumerate(catalogue_data.COLLECTIONS, 1):
        collections.append({"id": position, "slug": slug, "title": title,
                            "description": description, "position": position})
        links.extend({"collection_id": position, "product_id": ids[sku], "position": i}
                     for i, sku in enumerate(skus, 1))
    return collections, links


def build_images(products: list[dict]) -> tuple[list[dict], list[dict]]:
    """Image rows (no bytes: generate stays pure) and gallery rows, from the manifest."""
    manifest = image_manifest.load_manifest()
    ids = {p["slug"]: p["id"] for p in products}
    images: dict[str, dict] = {}
    gallery = []
    for slug, entries in manifest.items():
        for entry in entries:
            images.setdefault(entry.sha256, {
                "sha256": entry.sha256, "content_type": entry.content_type,
                "source_url": None, "licence": entry.licence,
                "credit": entry.credit})
            gallery.append({"product_id": ids[slug], "position": entry.position,
                            "image_sha256": entry.sha256, "alt": entry.alt})
    return list(images.values()), gallery


# --- order simulation ----------------------------------------------------------

def poisson(rng: random.Random, mean: float) -> int:
    """A Poisson draw by Knuth's method: fine for the small daily means here."""
    limit, k, p = math.exp(-mean), 0, rng.random()
    while p > limit:
        k += 1
        p *= rng.random()
    return k


def order_times(rng: random.Random, t: Timeline) -> list[datetime]:
    """Every order's placed-at time (UTC, sorted), day by London day, shaped by PATTERNS."""
    first_day, last_day = t.start.astimezone(LONDON).date(), t.end.astimezone(LONDON).date()
    hours = range(24)
    times = []
    day = first_day
    while day <= last_day:
        months_since_start = (day - first_day).days / 30.44
        expected = (BASE_PER_DAY * GROWTH ** months_since_start * WEEKDAY[day.weekday()]
                    * SEASON.get(day.month, 1))
        for _ in range(poisson(rng, expected)):
            hour = rng.choices(hours, weights=HOUR)[0]
            local = datetime.combine(day, time(hour, rng.randrange(60), rng.randrange(60)),
                                     tzinfo=LONDON)
            # The last day stops at 23:59, the simulated "now".
            times.append(min(local.astimezone(UTC), t.end))
        day += timedelta(days=1)
    return sorted(times)


def popularity(rng: random.Random, sellable: list[dict]) -> list[float]:
    """Each product's weight: 1 / rank ** POPULARITY_EXPONENT.

    The ranking puts deep-stocked products first and slow ones last (POPULARITY_ORDER),
    shuffled within each profile, so the best sellers are the cheap, well-stocked ones.
    The run-out products go first of all: best sellers whose deliveries stopped.
    """
    order = list(range(len(sellable)))
    rng.shuffle(order)
    # A stable sort: the shuffle survives within each group.
    order.sort(key=lambda i: (sellable[i]["sku"] not in RUN_OUT_SKUS,
                              POPULARITY_ORDER.index(STOCK_PROFILE[sellable[i]["sku"]])))
    weights = [0.0] * len(sellable)
    for rank, i in enumerate(order, start=1):
        weights[i] = 1 / rank ** POPULARITY_EXPONENT
    return weights


def pick_products(rng: random.Random, sellable: list[dict], weights: list[float],
                  n: int) -> list[dict]:
    """n distinct products, each drawn by popularity from those not yet picked."""
    pool, pool_weights, picked = list(sellable), list(weights), []
    for _ in range(n):
        i = rng.choices(range(len(pool)), weights=pool_weights)[0]
        picked.append(pool.pop(i))
        pool_weights.pop(i)
    return picked


def new_customer(rng: random.Random, customer_id: int,
                 joined: datetime) -> tuple[dict, DeliveryAddress, float]:
    """A customer joining with their first order: the row, their home, their loyalty."""
    first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
    name = f"{first} {last}"
    # 07700 900xxx is Ofcom's range reserved for drama: never a real number.
    phone = f"07700 900{rng.randrange(1000):03d}"
    city, area = rng.choices([(c, a) for c, a, _ in CITIES],
                             weights=[w for _, _, w in CITIES])[0]
    home = DeliveryAddress(
        name=name, phone=phone,
        line1=f"{rng.randint(1, 180)} {rng.choice(STREET_NAMES)} {rng.choice(STREET_KINDS)}",
        city=city,
        postcode=(f"{area}{rng.randint(1, 20)} "
                  f"{rng.randint(0, 9)}{rng.choice(INWARD_LETTERS)}{rng.choice(INWARD_LETTERS)}"),
    )
    loyalty = (0.0 if rng.random() < P_ONE_TIME
               else min(rng.paretovariate(LOYALTY_ALPHA), LOYALTY_CAP))
    row = {
        "id": customer_id, "name": name, "phone": phone, "created_at": joined,
        # The id suffix keeps emails unique even when names repeat.
        "email": f"{first}.{last}{customer_id}@example.com".lower(),
    }
    return row, home, loyalty


def pick_status(rng: random.Random, placed_at: datetime, end: datetime) -> str:
    age = end - placed_at
    if rng.random() < 0.07:
        return "cancelled"
    if age < timedelta(days=2):
        return rng.choice(["pending", "paid"])
    if age < timedelta(days=10):
        return "paid"
    return "fulfilled"


def simulate(rng: random.Random, t: Timeline,
             products: list[dict]) -> tuple[list[dict], dict]:
    """The order history and the customers it brings: (customers, data)."""
    on_hand = {p["id"]: 0 for p in products}
    reserved = {p["id"]: 0 for p in products}
    data = {k: [] for k in ("orders", "order_items", "order_addresses", "reservations",
                            "stock_movements", "payments", "order_requests", "refunds")}
    customers: list[dict] = []
    homes: dict[int, DeliveryAddress] = {}
    # Returning-customer candidates: id -> (loyalty, last order time). Loyalty 0 never returns.
    regulars: dict[int, tuple[float, datetime]] = {}

    def move(product_id, delta, reason, at, order_id=None):
        on_hand[product_id] += delta
        data["stock_movements"].append({
            "product_id": product_id, "quantity_delta": delta, "reason": reason,
            "order_id": order_id, "created_at": at,
        })

    def add_payment(order_id, amount, status, at):
        payment_id = len(data["payments"]) + 1
        data["payments"].append({
            "id": payment_id, "order_id": order_id, "amount": amount, "status": status,
            "provider_reference": None if status == "pending" else f"sim_{payment_id:06d}",
            "created_at": at, "updated_at": at + timedelta(seconds=rng.randint(1, 30)),
        })
        return payment_id

    def customer_for(placed_at: datetime) -> int:
        """A new customer with p = P_NEW, else a returning one weighted by loyalty and recency."""
        if regulars and rng.random() >= P_NEW:
            ids = list(regulars)
            weights = [loyalty * math.exp(-(placed_at - last).total_seconds() / 86_400
                                          / RECENCY_DAYS)
                       for loyalty, last in regulars.values()]
            customer_id = rng.choices(ids, weights=weights)[0]
            regulars[customer_id] = (regulars[customer_id][0], placed_at)
            return customer_id
        row, home, loyalty = new_customer(rng, len(customers) + 1, placed_at)
        customers.append(row)
        homes[row["id"]] = home
        if loyalty > 0:
            regulars[row["id"]] = (loyalty, placed_at)
        return row["id"]

    for product in products:
        if product["sku"] == LIMITED_SKU:
            move(product["id"], 2, "restock", product["created_at"])
        elif product["sku"] in LOW_STOCK_SKUS:
            move(product["id"], LOW_STOCK_OPENING[LOW_STOCK_SKUS.index(product["sku"])],
                 "restock", t.opening_stock_date)
        elif product["sku"] == SOLD_OUT_SKU:
            pass  # nothing on hand, and no movement to say otherwise
        elif product["sku"] == DISCONTINUED_SKU:
            # What was left when it was withdrawn: never sold, never restocked.
            move(product["id"], rng.randint(40, 120), "restock", t.opening_stock_date)
        else:
            opening = STOCK_PROFILES[STOCK_PROFILE[product["sku"]]][0]
            move(product["id"], rng.randint(*opening), "restock", t.opening_stock_date)

    # The scenario products and the discontinued one are never ordered.
    sellable = [p for p in products if p["active"] and p["sku"] not in UNORDERED_SKUS]
    weights = popularity(rng, sellable)
    run_out_from = t.end - timedelta(days=RUN_OUT_DAYS)
    run_out_ids = {p["id"] for p in sellable if p["sku"] in RUN_OUT_SKUS}

    def available(product_id: int) -> int:
        return on_hand[product_id] - reserved[product_id]

    def frozen(product_id: int, at: datetime) -> bool:
        """No more restocks: a run-out product in its last weeks."""
        return product_id in run_out_ids and at >= run_out_from

    for order_id, placed_at in enumerate(order_times(rng, t), start=1):
        customer_id = customer_for(placed_at)
        address = homes[customer_id]
        # A product that has run out for good can't be ordered.
        pool = [(p, w) for p, w in zip(sellable, weights, strict=True)
                if not (frozen(p["id"], placed_at) and available(p["id"]) == 0)]
        n_lines = rng.choices(list(LINES), weights=list(LINES.values()))[0]
        picked = pick_products(rng, [p for p, _ in pool], [w for _, w in pool], n_lines)
        if n_lines >= 2 and picked:
            pool_by_sku = {p["sku"]: p for p, _ in pool}
            chosen_skus = {p["sku"] for p in picked}
            for anchor_idx, anchor in enumerate(picked):
                companions = BUNDLE_AFFINITIES.get(anchor["sku"], ())
                if not companions or rng.random() >= BUNDLE_ATTACH_PROBABILITY:
                    continue
                replace_idx = len(picked) - 1 if anchor_idx != len(picked) - 1 else 0
                for comp_sku in companions:
                    if comp_sku in chosen_skus or comp_sku not in pool_by_sku:
                        continue
                    comp = pool_by_sku[comp_sku]
                    if frozen(comp["id"], placed_at) and available(comp["id"]) <= 0:
                        continue
                    chosen_skus.discard(picked[replace_idx]["sku"])
                    picked[replace_idx] = comp
                    chosen_skus.add(comp_sku)
                    break
                break
        items = []
        for p in picked:
            quantity = rng.choices(list(QUANTITY), weights=list(QUANTITY.values()))[0]
            if frozen(p["id"], placed_at):
                quantity = min(quantity, available(p["id"]))  # the last few, as many as are left
            items.append({
                "order_id": order_id, "product_id": p["id"], "quantity": quantity,
                "unit_price": price_at(p, placed_at, t.reprice_date), "unit_cost": p["unit_cost"],
                "product_name": p["name"], "sku": p["sku"],
            })
        total = money(sum(i["quantity"] * i["unit_price"] for i in items))
        status = pick_status(rng, placed_at, t.end)
        lines = sorted((i["product_id"], i["quantity"]) for i in items)

        data["orders"].append({
            "id": order_id, "customer_id": customer_id, "status": status, "total": total,
            "idempotency_key": f"seed-{order_id:06d}",
            "request_hash": request_hash(customer_id, lines, address),
            "public_token": f"{rng.getrandbits(128):032x}", "created_at": placed_at,
        })
        data["order_items"].extend(items)
        data["order_addresses"].append({"order_id": order_id, **dataclasses.asdict(address)})

        # Every checkout reserves stock. A sale that would take stock below the
        # product's restock trigger books a restock first (never for a frozen run-out).
        reservation_status = {"pending": "active", "cancelled": "released"}.get(status, "committed")
        for item in items:
            pid, qty = item["product_id"], item["quantity"]
            _, batch, trigger = STOCK_PROFILES[STOCK_PROFILE[item["sku"]]]
            while not frozen(pid, placed_at) and available(pid) - qty < trigger:
                move(pid, rng.randint(*batch), "restock", placed_at - timedelta(hours=1))
            data["reservations"].append({
                "order_id": order_id, "product_id": pid, "quantity": qty,
                "status": reservation_status, "expires_at": None, "created_at": placed_at,
            })
            if status == "pending":
                reserved[pid] += qty

        paid_at = placed_at + timedelta(minutes=rng.randint(1, 5))
        if status == "pending":
            add_payment(order_id, total, rng.choice(["pending", "unknown"]), paid_at)
        elif status == "cancelled":
            add_payment(order_id, total, "failed", paid_at)
        else:
            if rng.random() < 0.05:  # a declined first attempt, then a successful retry
                add_payment(order_id, total, "failed", paid_at)
                paid_at += timedelta(minutes=rng.randint(1, 10))
            payment_id = add_payment(order_id, total, "succeeded", paid_at)
            for item in items:
                move(item["product_id"], -item["quantity"], "sale", paid_at, order_id)

            refund_at = paid_at + timedelta(days=rng.randint(3, 20))
            if status == "fulfilled" and refund_at < t.end and rng.random() < 0.04:
                if len(items) > 1 and rng.random() < 0.5:   # refund one line
                    amount = money(items[0]["quantity"] * items[0]["unit_price"])
                    reason = "item returned"
                elif rng.random() < 0.5:                     # full refund
                    amount, reason = total, "order returned"
                else:                                        # goodwill partial refund
                    amount = money(total * Decimal(rng.choice([10, 20, 25])) / 100)
                    reason = "goodwill"
                data["refunds"].append({
                    "payment_id": payment_id, "amount": amount, "status": "succeeded",
                    "reason": reason, "created_at": refund_at,
                })

    by_order = {p["order_id"]: p for p in data["payments"]}
    order_lines: dict[int, list[dict]] = {}
    for line in data["order_items"]:
        order_lines.setdefault(line["order_id"], []).append(line)
    historical_payments = {r["payment_id"] for r in data["refunds"]}
    for refund in data["refunds"]:
        refund.update(source="historical", request_id=None, updated_at=refund["created_at"])
    for order in data["orders"]:
        payment = by_order[order["id"]]
        order["fulfilled_at"] = (
            min(payment["updated_at"] + timedelta(days=1), t.end)
            if order["status"] == "fulfilled" else None
        )
        order["cancelled_at"] = payment["updated_at"] if order["status"] == "cancelled" else None

    def request(order, kind, status, age, reason=None):
        created = t.end - age
        undo_until = created + timedelta(minutes=30)
        rows = data["order_requests"]
        request_id = len(rows) + 1
        rows.append({
            "id": request_id, "order_id": order["id"],
            "client_key": f"00000000-0000-0000-0000-{request_id:012d}",
            "kind": kind, "reason": reason, "status": status, "created_at": created,
            "undo_until": undo_until, "decided_at": None if status == "open" else undo_until,
        })
        return request_id, undo_until

    def refund(charge, request_id, source, amount, at, status="succeeded"):
        data["refunds"].append({
            "payment_id": charge["id"], "amount": amount, "status": status,
            "reason": None, "created_at": at, "updated_at": at,
            "source": source, "request_id": request_id,
        })

    eligible = [o for o in data["orders"] if by_order[o["id"]]["updated_at"] < t.end - timedelta(hours=3)]
    paid = [o for o in eligible if o["status"] == "paid"]
    if len(paid) >= 3:
        request(paid[-1], "cancel", "open", timedelta(minutes=10))
        request(paid[-2], "cancel", "open", timedelta(hours=2))
        order = paid[-3]
        request_id, cancelled_at = request(order, "cancel", "approved", timedelta(hours=2))
        order.update(status="cancelled", cancelled_at=cancelled_at)
        for line in order_lines[order["id"]]:
            move(line["product_id"], line["quantity"], "return", cancelled_at, order["id"])
        charge = by_order[order["id"]]
        refund(charge, request_id, "request", charge["amount"], cancelled_at)
    sent = [o for o in eligible if o["status"] == "fulfilled"
            and by_order[o["id"]]["id"] not in historical_payments]
    if len(sent) >= 2:
        request(sent[-1], "refund", "declined", timedelta(hours=2), "Ordered the wrong item")
        order = sent[-2]
        request_id, decided_at = request(order, "refund", "approved", timedelta(hours=2), "Damaged in transit")
        charge = by_order[order["id"]]
        refund(charge, request_id, "request", min(Decimal("20.00"), charge["amount"]), decided_at, "failed")
    expired = next((o for o in reversed(eligible)
                    if o["status"] == "cancelled" and by_order[o["id"]]["status"] == "failed"), None)
    if expired is not None:
        charge = by_order[expired["id"]]
        charged_at = expired["cancelled_at"] + timedelta(minutes=2)
        charge.update(status="succeeded", updated_at=charged_at)
        refund(charge, None, "late_charge", charge["amount"], charged_at)

    data["inventory"] = [{
        "product_id": pid, "on_hand": on_hand[pid], "reserved": reserved[pid],
        "updated_at": t.end,
    } for pid in on_hand]
    return customers, data


# --- writing ------------------------------------------------------------------

# Every table, children before their parents.
ALL_TABLES = ("refunds, order_requests, payments, stock_movements, reservations, inventory, "
              "order_addresses, order_items, orders, customers, "
              "collection_products, collections, product_images, images, products, categories")

COLUMNS = {
    "categories": ["slug", "title", "description", "position"],
    "products": ["sku", "slug", "name", "brand", "category", "tagline", "description", "specs",
                 "price", "unit_cost", "lead_time_days", "active", "created_at"],
    "images": ["sha256", "content_type", "data", "source_url", "licence", "credit"],
    "product_images": ["product_id", "position", "image_sha256", "alt"],
    "collections": ["slug", "title", "description", "position"],
    "collection_products": ["collection_id", "product_id", "position"],
    "customers": ["name", "email", "phone", "created_at"],
    "orders": ["customer_id", "status", "total", "idempotency_key", "request_hash",
               "public_token", "created_at", "fulfilled_at", "cancelled_at"],
    "order_items": ["order_id", "product_id", "quantity", "unit_price", "unit_cost",
                    "product_name", "sku"],
    "order_addresses": ["order_id", "name", "phone", "company", "vat_number", "line1", "line2",
                        "city", "postcode", "country"],
    "inventory": ["product_id", "on_hand", "reserved", "updated_at"],
    "reservations": ["order_id", "product_id", "quantity", "status", "expires_at", "created_at"],
    "stock_movements": ["product_id", "quantity_delta", "reason", "order_id", "created_at"],
    "payments": ["order_id", "amount", "status", "provider_reference", "created_at", "updated_at"],
    "order_requests": ["order_id", "client_key", "kind", "reason", "status", "created_at",
                       "undo_until", "decided_at"],
    "refunds": ["payment_id", "amount", "status", "reason", "created_at", "updated_at",
                "source", "request_id"],
}

# Parent tables: other rows reference their ids, so each insert is checked
# against the id the simulation assumed.
TABLES_WITH_PLANNED_IDS = {"products", "collections", "customers", "orders", "payments", "order_requests"}


def insert_rows(cur: psycopg.Cursor, table: str, rows: list[dict]) -> None:
    if not rows:
        return
    columns = COLUMNS[table]
    # Table and column names come from the constants above, never from input.
    sql = (f"INSERT INTO {table} ({', '.join(columns)}) "
           f"VALUES ({', '.join(['%s'] * len(columns))})")
    params = [[Jsonb(row[c]) if c == "specs" else row[c] for c in columns] for row in rows]
    if table in TABLES_WITH_PLANNED_IDS:
        # returning=True sends every row in one batch and keeps each RETURNING result.
        # Each inserted row produces its own result set; walk them with nextset().
        cur.executemany(sql + " RETURNING id", params, returning=True)
        assigned = []
        while True:
            assigned.append(cur.fetchone()[0])
            if not cur.nextset():
                break
        planned = [row["id"] for row in rows]
        if assigned != planned:
            raise RuntimeError(f"{table}: database assigned ids that differ from the plan")
    else:
        cur.executemany(sql, params)


PLACEHOLDER_PREFIX = b"placeholder:"


def write(conn: psycopg.Connection, products, customers, data, *,
          image_bytes: Callable[[str], bytes] | None = None) -> None:
    """Load the dataset. image_bytes(sha) supplies each photo's bytes; the key stays the
    manifest's. With None, each image gets placeholder bytes and a key recomputed from them."""
    keys: dict[str, str] = {}
    image_rows = []
    for image in data["images"]:
        if image_bytes is None:
            blob = PLACEHOLDER_PREFIX + image["sha256"].encode()
            key = hashlib.sha256(blob).hexdigest()
        else:
            blob, key = image_bytes(image["sha256"]), image["sha256"]
        keys[image["sha256"]] = key
        image_rows.append({**image, "sha256": key, "data": blob})
    gallery = [{**row, "image_sha256": keys[row["image_sha256"]]}
               for row in data["product_images"]]

    with conn.cursor() as cur:
        # RESTART IDENTITY makes the ids start at 1 again, matching the plan.
        cur.execute(f"TRUNCATE {ALL_TABLES} RESTART IDENTITY")
        insert_rows(cur, "categories", data["categories"])
        insert_rows(cur, "products", products)
        insert_rows(cur, "collections", data["collections"])
        insert_rows(cur, "collection_products", data["collection_products"])
        insert_rows(cur, "images", image_rows)
        insert_rows(cur, "product_images", gallery)
        insert_rows(cur, "customers", customers)
        for table in ("orders", "order_items", "order_addresses", "inventory", "reservations",
                      "stock_movements", "payments", "order_requests", "refunds"):
            insert_rows(cur, table, data[table])


def generate(seed: int, end_date: date) -> tuple[list[dict], list[dict], dict]:
    """Build the whole dataset in memory, its history ending on end_date (London).

    Pure: touches no database and reads no clock.
    """
    rng = random.Random(seed)
    t = timeline(end_date)
    products = build_products(rng, t)
    customers, data = simulate(rng, t, products)
    data["categories"] = build_categories()
    data["collections"], data["collection_products"] = build_collections(products)
    data["images"], data["product_images"] = build_images(products)
    return products, customers, data


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Load deterministic demo data.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--end-date", type=date.fromisoformat, default=None,
                        help="last day of the history, YYYY-MM-DD (default: yesterday in London)")
    args = parser.parse_args(argv)

    if settings.app_env != "demo":
        sys.exit(f"Refusing to seed: APP_ENV is {settings.app_env!r}, not 'demo'.")

    end_date = args.end_date or default_end_date()
    products, customers, data = generate(args.seed, end_date)

    # One transaction: commits on success, rolls back everything on any error,
    # so the database is never left half-seeded.
    with db.connect() as conn, conn.transaction():
        write(conn, products, customers, data, image_bytes=image_manifest.cached_bytes)

    counts = {"products": len(products), "customers": len(customers),
              **{t: len(data[t]) for t in COLUMNS if t in data}}
    print(f"Seeded (seed={args.seed}, ending {end_date}): " + ", ".join(f"{n} {t}" for t, n in counts.items()))


if __name__ == "__main__":
    main()
