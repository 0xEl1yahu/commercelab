"""Unit tests for pure analytics engines in commercelab/analytics/insights.py."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pandas as pd

from commercelab.analytics.insights import (
    compute_basket_affinity,
    compute_demand_forecast,
    compute_rfm,
    compute_supply_chain,
)

AS_OF = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def test_rfm_empty_returns_five_zeroed_segments():
    df = pd.DataFrame(columns=["order_id", "customer_id", "created_at", "net_pence"])
    result = compute_rfm(df, as_of=AS_OF)
    assert result["total_customers"] == 0
    assert [s["segment"] for s in result["segments"]] == [
        "Champions", "Loyal", "New / Promising", "At Risk", "Hibernating / One-time",
    ]
    assert all(s["customer_count"] == 0 and s["median_recency_days"] is None for s in result["segments"])


def test_rfm_frequency_tiers_keep_one_time_buyers_out_of_loyal():
    # 70% one-time buyers (like seed 42): must never be promoted to Loyal or Champions.
    rows = []
    oid = 1
    # 7 one-time buyers: 3 recent (New/Promising), 4 old (Hibernating/One-time)
    for cid in range(1, 8):
        days_ago = 5 if cid <= 3 else 120
        rows.append((oid, cid, AS_OF - timedelta(days=days_ago), 5000))
        oid += 1
    # 1 Champion: 6 recent high-spend orders
    for d in [1, 10, 20, 30, 40, 50]:
        rows.append((oid, 100, AS_OF - timedelta(days=d), 50000))
        oid += 1
    # 1 At Risk: 4 old high-spend orders (last was 140 days ago)
    for d in [140, 150, 160, 170]:
        rows.append((oid, 101, AS_OF - timedelta(days=d), 40000))
        oid += 1
    # 1 Loyal: 3 recent moderate orders
    for d in [8, 25, 45]:
        rows.append((oid, 102, AS_OF - timedelta(days=d), 10000))
        oid += 1

    df = pd.DataFrame(rows, columns=["order_id", "customer_id", "created_at", "net_pence"])
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True)

    result = compute_rfm(df, as_of=AS_OF)
    by_seg = {s["segment"]: s for s in result["segments"]}
    assert result["total_customers"] == 10
    assert by_seg["Champions"]["customer_count"] == 1
    assert by_seg["Champions"]["revenue"] == Decimal("3000.00")
    assert by_seg["Loyal"]["customer_count"] == 1
    assert by_seg["At Risk"]["customer_count"] == 1
    assert by_seg["New / Promising"]["customer_count"] == 3
    assert by_seg["Hibernating / One-time"]["customer_count"] == 4


def test_basket_affinity_computes_lift_confidence_and_filters_noise():
    # 20 total orders:
    # - Orders 1..8 contain A + B (co=8)
    # - Orders 9..10 contain A only (count(A)=10)
    # - Orders 11..12 contain B only (count(B)=10)
    # - Orders 13..20 contain C only (count(C)=8)
    # Lift(A, B) = (8 * 20) / (10 * 10) = 1.6
    rows = []
    for oid in range(1, 9):
        rows.append((oid, 1, "SKU-A", "Monitor", "monitor", "monitors"))
        rows.append((oid, 2, "SKU-B", "Light Bar", "light-bar", "desk"))
    for oid in range(9, 11):
        rows.append((oid, 1, "SKU-A", "Monitor", "monitor", "monitors"))
    for oid in range(11, 13):
        rows.append((oid, 2, "SKU-B", "Light Bar", "light-bar", "desk"))
    for oid in range(13, 21):
        rows.append((oid, 3, "SKU-C", "Cable", "cable", "cables"))

    df = pd.DataFrame(rows, columns=["order_id", "product_id", "sku", "product_name", "slug", "category"])
    pairs = compute_basket_affinity(df, min_co_orders=5, min_lift=1.2)
    assert len(pairs) == 1
    p = pairs[0]
    assert (p["anchor_sku"], p["companion_sku"]) == ("SKU-A", "SKU-B")
    assert p["co_orders"] == 8
    assert p["support_percent"] == 40.0
    assert p["confidence_percent"] == 80.0
    assert p["lift"] == 1.6


def test_forecast_short_history_and_non_negative_bounds():
    # Empty shop -> zeroed projections, None backtest, multiplier 1.0
    empty = pd.DataFrame(columns=["created_at", "total_pence"])
    res_empty = compute_demand_forecast(empty, as_of=AS_OF, horizon_days=14)
    assert res_empty["training_days"] == 0
    assert res_empty["projected_revenue"] == Decimal("0.00")
    assert res_empty["demand_multiplier"] == 1.0
    assert res_empty["backtest"]["revenue_mae"] is None
    assert len(res_empty["projections"]) == 14

    # Steep downward trend -> mid, low, high must all stay >= 0 with 0 <= low <= mid <= high
    rows = []
    for day_offset in range(40, 0, -1):
        ts = AS_OF - timedelta(days=day_offset)
        rev = max(100, (day_offset - 5) * 1000)
        rows.append((ts, rev))
    df = pd.DataFrame(rows, columns=["created_at", "total_pence"])
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True)
    res = compute_demand_forecast(df, as_of=AS_OF, horizon_days=14)
    assert res["backtest"]["revenue_mae"] is not None
    assert "heuristic" in res["band_note"].lower()
    for pt in res["projections"]:
        assert Decimal("0.00") <= pt["revenue_low"] <= pt["revenue_mid"] <= pt["revenue_high"]
        assert 0 <= pt["orders_low"] <= pt["orders_mid"] <= pt["orders_high"]


def test_supply_chain_lead_time_margins_and_forecast_coverage():
    # VAT is gross / 6: £120.00 gross -> £100.00 ex-VAT; £60.00 unit_cost -> 40.0% margin, £40/unit profit.
    rows = [
        # Urgent stockout_before_arrival: sold 28 in 28d (1/day), multiplier 1.5 -> 1.5/day.
        # available=10 -> 6.67d cover < lead_time 14d -> stockout_before_arrival!
        (1, "MON-1", "4K Monitor", "4k-monitor", "monitors", 12000, 6000, 14, 10, 28),
        # Order now: sold 28 in 28d, multiplier 1.5 -> 1.5/day.
        # available=12 -> 8.0d cover, lead_time=5d, buffer=7d -> 5 <= 8 < 12 -> order_now!
        (2, "KEY-1", "Keyboard", "keyboard", "keyboards", 12000, 6000, 5, 12, 28),
        # Overstock (zero sales, available=20): tied up = 20 * £60 = £1200
        (3, "SLOW-1", "Slow Dock", "slow-dock", "cables", 12000, 6000, 5, 20, 0),
        # Healthy stock: sold 28 in 28d -> 1.5/day, available=60 -> 40d cover (neither restock nor overstock)
        (4, "OK-1", "Mouse", "mouse", "mice", 12000, 6000, 5, 60, 28),
    ]
    df = pd.DataFrame(
        rows,
        columns=[
            "product_id", "sku", "name", "slug", "category",
            "price_pence", "unit_cost_pence", "lead_time_days", "available", "sold_28d",
        ],
    )
    res = compute_supply_chain(df, horizon_days=14, demand_multiplier=1.5)
    assert res["restock_sku_count"] == 2
    assert res["stockout_before_arrival_count"] == 1
    assert res["overstock_sku_count"] == 1
    assert res["total_tied_up_cost"] == Decimal("1200.00")

    urgent = res["order_more"][0]
    assert urgent["sku"] == "MON-1"
    assert urgent["urgency"] == "stockout_before_arrival"
    assert urgent["margin_percent"] == 40.0
    # 14d projected_units = ceil(1.5 * 14) = 21; available = 10 -> shortfall = 11 -> profit at risk = 11 * £40 = £440
    assert urgent["projected_units"] == 21
    assert urgent["profit_at_risk"] == Decimal("440.00")
    assert urgent["horizon_coverage_percent"] < 50.0
    # suggested_reorder_qty = ceil((14 + 30) * 1.5) - 10 = 66 - 10 = 56
    assert urgent["suggested_reorder_qty"] == 56
    assert urgent["estimated_reorder_cost"] == Decimal("3360.00")

    order_now = res["order_more"][1]
    assert order_now["sku"] == "KEY-1"
    assert order_now["urgency"] == "order_now"

    overstock = res["order_less"][0]
    assert overstock["sku"] == "SLOW-1"
    assert overstock["days_of_cover"] is None
    assert overstock["tied_up_cost"] == Decimal("1200.00")
    assert 0.0 < res["forecast_coverage_percent"] < 100.0
