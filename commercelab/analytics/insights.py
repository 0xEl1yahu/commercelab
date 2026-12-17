"""Pure pandas + NumPy engines for /admin/insights.

Covers:
  1. RFM customer segmentation (net of succeeded refunds, tie-safe frequency tiers, zero PII)
  2. Basket affinity ("Bought together": support, confidence, lift)
  3. OLS demand forecast (linear trend + weekday seasonality, constant-width residual
     heuristic band, 14-day holdout backtest)
  4. Supply-chain intelligence (supplier lead times, ex-VAT margins, profit at risk,
     forecast-adjusted coverage, Order more vs Order less)
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

import numpy as np
import pandas as pd

from commercelab.analytics.windows import LONDON
from commercelab.domain.pricing import vat_included

SEGMENT_ORDER: tuple[str, ...] = (
    "Champions",
    "Loyal",
    "New / Promising",
    "At Risk",
    "Hibernating / One-time",
)

BAND_NOTE = (
    "Shaded band is a constant-width residual-based heuristic (±1.28σ of in-sample OLS "
    "residuals, floored at £0), not a formal prediction interval."
)
SCALING_NOTE = (
    "Per-SKU projected demand scales 28-day velocity by the shop-wide forecast multiplier "
    "(baseline assumption: proportional demand shifts across SKUs)."
)
RFM_REVENUE_NOTE = (
    "RFM spend is net of succeeded refunds so refunded orders do not inflate customer value; "
    "demand forecasts model gross checkout demand."
)


def _pence_to_decimal(pence: float) -> Decimal:
    rounded = int(Decimal(str(pence)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return (Decimal(rounded) / Decimal(100)).quantize(Decimal("0.01"))


def _frequency_score(freq: int) -> int:
    if freq <= 1:
        return 1
    if freq == 2:
        return 2
    if freq == 3:
        return 3
    if freq <= 5:
        return 4
    return 5


def _assign_segment(r: int, f: int, m: int) -> str:
    if r >= 4 and f >= 4 and m >= 4:
        return "Champions"
    if f >= 3 and r >= 3:
        return "Loyal"
    if r >= 4 and f <= 2:
        return "New / Promising"
    if r <= 2 and (f >= 3 or m >= 4):
        return "At Risk"
    return "Hibernating / One-time"


def compute_rfm(orders_df: pd.DataFrame, *, as_of: datetime) -> dict:
    """Score buyers into 5 mutually exclusive RFM segments."""
    if orders_df.empty:
        return {
            "total_customers": 0,
            "revenue_basis_note": RFM_REVENUE_NOTE,
            "segments": [
                {
                    "segment": seg,
                    "customer_count": 0,
                    "customer_share_percent": 0.0,
                    "revenue": Decimal("0.00"),
                    "revenue_share_percent": 0.0,
                    "avg_order_value": Decimal("0.00"),
                    "median_recency_days": None,
                }
                for seg in SEGMENT_ORDER
            ],
        }

    as_of_ts = pd.Timestamp(as_of)
    grouped = (
        orders_df.groupby("customer_id", as_index=False)
        .agg(
            last_order=("created_at", "max"),
            frequency=("order_id", "count"),
            monetary_pence=("net_pence", "sum"),
        )
    )
    grouped["monetary_pence"] = grouped["monetary_pence"].clip(lower=0)
    grouped["recency_days"] = (
        (as_of_ts - grouped["last_order"]).dt.total_seconds() / 86400.0
    ).clip(lower=0.0).astype(int)

    n = len(grouped)
    grouped["f_score"] = grouped["frequency"].map(_frequency_score)
    if n < 5:
        grouped["r_score"] = grouped["recency_days"].map(
            lambda d: 5 if d <= 30 else (3 if d <= 90 else 1)
        )
    else:
        r_rank = grouped["recency_days"].rank(method="average", ascending=False)
        grouped["r_score"] = np.ceil(5.0 * r_rank / n).clip(1, 5).astype(int)
    m_rank = grouped["monetary_pence"].rank(method="average", ascending=True)
    grouped["m_score"] = np.ceil(5.0 * m_rank / n).clip(1, 5).astype(int)

    grouped["segment"] = [
        _assign_segment(int(r), int(f), int(m))
        for r, f, m in zip(grouped["r_score"], grouped["f_score"], grouped["m_score"], strict=True)
    ]

    total_customers = int(n)
    total_revenue_pence = int(grouped["monetary_pence"].sum())
    segments = []
    for seg in SEGMENT_ORDER:
        sub = grouped[grouped["segment"] == seg]
        count = len(sub)
        rev_pence = int(sub["monetary_pence"].sum()) if count else 0
        seg_orders = int(sub["frequency"].sum()) if count else 0
        aov = _pence_to_decimal(rev_pence / seg_orders) if seg_orders else Decimal("0.00")
        median_recency = round(float(sub["recency_days"].median()), 1) if count else None
        segments.append({
            "segment": seg,
            "customer_count": count,
            "customer_share_percent": round(100.0 * count / total_customers, 1) if total_customers else 0.0,
            "revenue": _pence_to_decimal(rev_pence),
            "revenue_share_percent": (
                round(100.0 * rev_pence / total_revenue_pence, 1) if total_revenue_pence > 0 else 0.0
            ),
            "avg_order_value": aov,
            "median_recency_days": median_recency,
        })

    return {
        "total_customers": total_customers,
        "revenue_basis_note": RFM_REVENUE_NOTE,
        "segments": segments,
    }


def compute_basket_affinity(
    order_products_df: pd.DataFrame,
    *,
    min_co_orders: int = 5,
    min_lift: float = 1.2,
    limit: int = 12,
) -> list[dict]:
    """Top co-purchased active product pairs ranked by Lift."""
    if order_products_df.empty:
        return []

    dedup = order_products_df.drop_duplicates(subset=["order_id", "product_id"])
    total_orders = int(dedup["order_id"].nunique())
    if total_orders == 0:
        return []

    product_counts = dedup.groupby("product_id")["order_id"].nunique().to_dict()
    meta = (
        dedup.drop_duplicates(subset=["product_id"])
        .set_index("product_id")[["sku", "product_name", "slug"]]
        .to_dict("index")
    )

    pairs = dedup[["order_id", "product_id"]].merge(
        dedup[["order_id", "product_id"]], on="order_id", suffixes=("_a", "_b")
    )
    pairs = pairs[pairs["product_id_a"] < pairs["product_id_b"]]
    if pairs.empty:
        return []

    counts = (
        pairs.groupby(["product_id_a", "product_id_b"], as_index=False)["order_id"]
        .count()
        .rename(columns={"order_id": "co_orders"})
    )
    counts = counts[counts["co_orders"] >= min_co_orders]
    if counts.empty:
        return []

    results = []
    for row in counts.itertuples(index=False):
        pid_a, pid_b, co = int(row.product_id_a), int(row.product_id_b), int(row.co_orders)
        ca, cb = int(product_counts[pid_a]), int(product_counts[pid_b])
        lift = (co * total_orders) / (ca * cb)
        if lift < min_lift:
            continue
        conf_a = 100.0 * co / ca
        conf_b = 100.0 * co / cb
        ma, mb = meta[pid_a], meta[pid_b]
        # Stronger direction (higher confidence) goes first; tie-break by SKU.
        if conf_a > conf_b or (conf_a == conf_b and ma["sku"] <= mb["sku"]):
            anchor, companion, confidence = ma, mb, conf_a
        else:
            anchor, companion, confidence = mb, ma, conf_b
        results.append({
            "anchor_sku": anchor["sku"],
            "anchor_name": anchor["product_name"],
            "anchor_slug": anchor["slug"],
            "companion_sku": companion["sku"],
            "companion_name": companion["product_name"],
            "companion_slug": companion["slug"],
            "co_orders": co,
            "support_percent": round(100.0 * co / total_orders, 2),
            "confidence_percent": round(confidence, 1),
            "lift": round(lift, 2),
        })

    results.sort(key=lambda r: (-r["lift"], -r["co_orders"], r["anchor_sku"], r["companion_sku"]))
    return results[:limit]


def _design_matrix(dates: list[date], origin: date) -> np.ndarray:
    n = len(dates)
    X = np.zeros((n, 8), dtype=np.float64)
    X[:, 0] = 1.0
    for i, d in enumerate(dates):
        X[i, 1] = float((d - origin).days)
        dow = d.weekday()
        if dow < 6:  # Sunday (6) is the baseline
            X[i, 2 + dow] = 1.0
    return X


def _fit_and_predict(
    train_dates: list[date],
    y: np.ndarray,
    future_dates: list[date],
    origin: date,
) -> tuple[np.ndarray, float]:
    n = len(train_dates)
    if n == 0:
        return np.zeros(len(future_dates), dtype=np.float64), 0.0
    if n < 8:
        mean_val = float(np.mean(y))
        return np.full(len(future_dates), max(0.0, mean_val), dtype=np.float64), 0.0
    X_train = _design_matrix(train_dates, origin)
    coef, *_ = np.linalg.lstsq(X_train, y, rcond=None)
    resid = y - X_train @ coef
    sigma = float(np.sqrt(np.sum(resid ** 2) / (n - 8))) if n > 8 else 0.0
    X_future = _design_matrix(future_dates, origin)
    preds = np.maximum(0.0, X_future @ coef)
    return preds, sigma


def compute_demand_forecast(
    daily_orders_df: pd.DataFrame,
    *,
    as_of: datetime,
    horizon_days: Literal[14, 30] = 14,
) -> dict:
    """OLS trend + weekday demand forecast with residual heuristic band and 14d backtest."""
    today_london = as_of.astimezone(LONDON).date()
    end_day = today_london - timedelta(days=1)
    window_start = today_london - timedelta(days=180)
    future_dates = [today_london + timedelta(days=i) for i in range(horizon_days)]

    if daily_orders_df.empty:
        return {
            "horizon_days": horizon_days,
            "training_days": 0,
            "projected_revenue": Decimal("0.00"),
            "projected_orders": 0,
            "demand_multiplier": 1.0,
            "band_note": BAND_NOTE,
            "backtest": {
                "holdout_days": 14,
                "revenue_mae": None,
                "revenue_mape_percent": None,
                "orders_mae": None,
            },
            "actuals": [],
            "projections": [
                {
                    "date": d.isoformat(),
                    "revenue_low": Decimal("0.00"),
                    "revenue_mid": Decimal("0.00"),
                    "revenue_high": Decimal("0.00"),
                    "orders_low": 0,
                    "orders_mid": 0,
                    "orders_high": 0,
                }
                for d in future_dates
            ],
        }

    local_days = daily_orders_df["created_at"].dt.tz_convert(LONDON).dt.date
    daily = (
        daily_orders_df.assign(day=local_days)
        .groupby("day", as_index=False)
        .agg(revenue_pence=("total_pence", "sum"), orders=("total_pence", "count"))
    )
    daily = daily[(daily["day"] >= window_start) & (daily["day"] <= end_day)]
    if daily.empty:
        return compute_demand_forecast(
            pd.DataFrame(columns=["created_at", "total_pence"]),
            as_of=as_of,
            horizon_days=horizon_days,
        )

    first_day = max(window_start, min(daily["day"]))
    n_days = (end_day - first_day).days + 1
    train_dates = [first_day + timedelta(days=i) for i in range(n_days)]
    rev_map = dict(zip(daily["day"], daily["revenue_pence"], strict=True))
    ord_map = dict(zip(daily["day"], daily["orders"], strict=True))
    y_rev = np.array([float(rev_map.get(d, 0)) for d in train_dates], dtype=np.float64)
    y_ord = np.array([float(ord_map.get(d, 0)) for d in train_dates], dtype=np.float64)

    # 14-day holdout backtest when >= 28 days of history exist.
    holdout = 14
    rev_mae: Decimal | None = None
    rev_mape: float | None = None
    ord_mae: float | None = None
    if n_days >= 28:
        split = n_days - holdout
        bt_rev, _ = _fit_and_predict(train_dates[:split], y_rev[:split], train_dates[split:], first_day)
        bt_ord, _ = _fit_and_predict(train_dates[:split], y_ord[:split], train_dates[split:], first_day)
        actual_rev = y_rev[split:]
        actual_ord = y_ord[split:]
        rev_mae = _pence_to_decimal(float(np.mean(np.abs(actual_rev - bt_rev))))
        ord_mae = round(float(np.mean(np.abs(actual_ord - bt_ord))), 1)
        nz = actual_rev > 0
        if np.any(nz):
            rev_mape = round(float(np.mean(np.abs((actual_rev[nz] - bt_rev[nz]) / actual_rev[nz])) * 100.0), 1)

    pred_rev, sigma_rev = _fit_and_predict(train_dates, y_rev, future_dates, first_day)
    pred_ord, sigma_ord = _fit_and_predict(train_dates, y_ord, future_dates, first_day)

    # Shop-wide demand multiplier: projected daily orders / last-28d historical daily orders.
    recent_ord = y_ord[-28:] if len(y_ord) >= 1 else y_ord
    hist_daily_ord = float(np.mean(recent_ord)) if len(recent_ord) > 0 else 0.0
    proj_daily_ord = float(np.mean(pred_ord)) if len(pred_ord) > 0 else 0.0
    if hist_daily_ord > 0:
        multiplier = max(0.5, min(2.5, proj_daily_ord / hist_daily_ord))
    else:
        multiplier = 1.0

    projections = []
    total_proj_rev = Decimal("0.00")
    total_proj_ord = 0
    for i, d in enumerate(future_dates):
        mid_r = max(0.0, float(pred_rev[i]))
        low_r = max(0.0, mid_r - 1.28 * sigma_rev)
        high_r = max(mid_r, mid_r + 1.28 * sigma_rev)
        mid_o = max(0, round(float(pred_ord[i])))
        low_o = max(0, round(float(pred_ord[i]) - 1.28 * sigma_ord))
        high_o = max(mid_o, round(float(pred_ord[i]) + 1.28 * sigma_ord))
        low_o = min(low_o, mid_o)

        mid_r_dec = _pence_to_decimal(mid_r)
        low_r_dec = min(_pence_to_decimal(low_r), mid_r_dec)
        high_r_dec = max(_pence_to_decimal(high_r), mid_r_dec)
        total_proj_rev += mid_r_dec
        total_proj_ord += mid_o
        projections.append({
            "date": d.isoformat(),
            "revenue_low": low_r_dec,
            "revenue_mid": mid_r_dec,
            "revenue_high": high_r_dec,
            "orders_low": low_o,
            "orders_mid": mid_o,
            "orders_high": high_o,
        })

    # Return last 30 actual days for chart continuity.
    actual_slice = slice(max(0, n_days - 30), n_days)
    actuals = [
        {
            "date": d.isoformat(),
            "revenue": _pence_to_decimal(rev_map.get(d, 0)),
            "orders": int(ord_map.get(d, 0)),
        }
        for d in train_dates[actual_slice]
    ]

    return {
        "horizon_days": horizon_days,
        "training_days": n_days,
        "projected_revenue": total_proj_rev,
        "projected_orders": total_proj_ord,
        "demand_multiplier": round(multiplier, 3),
        "band_note": BAND_NOTE,
        "backtest": {
            "holdout_days": holdout,
            "revenue_mae": rev_mae,
            "revenue_mape_percent": rev_mape,
            "orders_mae": ord_mae,
        },
        "actuals": actuals,
        "projections": projections,
    }


def compute_supply_chain(
    stock_df: pd.DataFrame,
    *,
    horizon_days: Literal[14, 30] = 14,
    demand_multiplier: float = 1.0,
    safety_buffer_days: int = 7,
    target_cover_days: int = 30,
    overstock_threshold_days: int = 90,
    limit: int = 12,
) -> dict:
    """Lead-time, margin, and forecast-adjusted supply-chain intelligence."""
    if stock_df.empty:
        return {
            "restock_sku_count": 0,
            "stockout_before_arrival_count": 0,
            "total_reorder_cost": Decimal("0.00"),
            "total_profit_at_risk": Decimal("0.00"),
            "overstock_sku_count": 0,
            "total_tied_up_cost": Decimal("0.00"),
            "forecast_coverage_percent": 100.0,
            "scaling_note": SCALING_NOTE,
            "order_more": [],
            "order_less": [],
        }

    order_more_all = []
    order_less_all = []
    total_projected_units = 0
    total_covered_units = 0

    for row in stock_df.itertuples(index=False):
        price_pence = int(row.price_pence)
        unit_cost_pence = int(row.unit_cost_pence)
        lead_time = int(row.lead_time_days)
        avail = int(row.available)
        sold_28d = int(row.sold_28d)

        price_dec = _pence_to_decimal(price_pence)
        vat_dec = vat_included(price_dec)
        price_ex_vat_pence = int(((price_dec - vat_dec) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        unit_margin_pence = price_ex_vat_pence - unit_cost_pence
        margin_percent = (
            round(100.0 * unit_margin_pence / price_ex_vat_pence, 1)
            if price_ex_vat_pence > 0
            else 0.0
        )

        projected_daily_rate = (sold_28d / 28.0) * demand_multiplier
        projected_units = math.ceil(projected_daily_rate * horizon_days) if sold_28d > 0 else 0
        if projected_units > 0:
            total_projected_units += projected_units
            total_covered_units += min(avail, projected_units)

        days_of_cover = (avail / projected_daily_rate) if projected_daily_rate > 0 else None
        horizon_cov = (
            min(100.0, 100.0 * avail / projected_units) if projected_units > 0 else 100.0
        )

        if sold_28d > 0 and days_of_cover is not None and days_of_cover < lead_time + safety_buffer_days:
            urgency = "stockout_before_arrival" if days_of_cover < lead_time else "order_now"
            target_units = math.ceil((lead_time + target_cover_days) * projected_daily_rate)
            reorder_qty = max(1, target_units - avail)
            shortfall = max(0, projected_units - avail)
            profit_at_risk = _pence_to_decimal(shortfall * max(0, unit_margin_pence))
            order_more_all.append({
                "sku": row.sku,
                "name": row.name,
                "slug": row.slug,
                "category": row.category,
                "available": avail,
                "lead_time_days": lead_time,
                "daily_velocity": round(projected_daily_rate, 2),
                "projected_units": projected_units,
                "days_of_cover": round(days_of_cover, 1),
                "horizon_coverage_percent": round(horizon_cov, 1),
                "urgency": urgency,
                "margin_percent": margin_percent,
                "suggested_reorder_qty": reorder_qty,
                "estimated_reorder_cost": _pence_to_decimal(reorder_qty * unit_cost_pence),
                "profit_at_risk": profit_at_risk,
            })
        elif (sold_28d > 0 and days_of_cover is not None and days_of_cover > overstock_threshold_days) or (
            sold_28d == 0 and avail >= 10
        ):
            order_less_all.append({
                "sku": row.sku,
                "name": row.name,
                "slug": row.slug,
                "category": row.category,
                "available": avail,
                "lead_time_days": lead_time,
                "daily_velocity": round(projected_daily_rate, 2),
                "days_of_cover": round(days_of_cover, 1) if days_of_cover is not None else None,
                "margin_percent": margin_percent,
                "tied_up_cost": _pence_to_decimal(avail * unit_cost_pence),
            })

    order_more_all.sort(
        key=lambda r: (
            r["urgency"] != "stockout_before_arrival",
            r["days_of_cover"],
            -r["profit_at_risk"],
            r["sku"],
        )
    )
    order_less_all.sort(key=lambda r: (-r["tied_up_cost"], -r["available"], r["sku"]))

    forecast_cov = (
        round(100.0 * total_covered_units / total_projected_units, 1)
        if total_projected_units > 0
        else 100.0
    )

    return {
        "restock_sku_count": len(order_more_all),
        "stockout_before_arrival_count": sum(
            1 for r in order_more_all if r["urgency"] == "stockout_before_arrival"
        ),
        "total_reorder_cost": sum(
            (r["estimated_reorder_cost"] for r in order_more_all), Decimal("0.00")
        ),
        "total_profit_at_risk": sum(
            (r["profit_at_risk"] for r in order_more_all), Decimal("0.00")
        ),
        "overstock_sku_count": len(order_less_all),
        "total_tied_up_cost": sum(
            (r["tied_up_cost"] for r in order_less_all), Decimal("0.00")
        ),
        "forecast_coverage_percent": forecast_cov,
        "scaling_note": SCALING_NOTE,
        "order_more": order_more_all[:limit],
        "order_less": order_less_all[:limit],
    }
