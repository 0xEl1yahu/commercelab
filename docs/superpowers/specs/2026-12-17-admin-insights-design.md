# Admin Insights: RFM Segments, Basket Affinity, and Supply-Chain Forecasting

**Status:** Approved by owner (17 December 2026).

---

## Intent

The existing `/admin` dashboard answers *"how is the shop doing right now?"* (live revenue, margin, stock alerts, order queue). This feature adds a dedicated **`/admin/insights`** page backed by **PostgreSQL + pandas + NumPy** to answer three deeper decision-making questions:

1. **Supply chain & demand planning** *(Owner priority)*: what daily revenue and order volume should we expect over the next 14–30 days, which SKUs need **ordering more** (low days-of-cover, suggested reorder quantity & estimated reorder cost), and which SKUs should we **order less** of (overstock / slow-moving inventory tying up working capital)?
2. **Customer segments (RFM)**: how much revenue comes from Champions and Loyal repeat buyers vs At Risk and One-time customers, without exposing customer PII?
3. **Basket affinity ("Bought together")**: which product pairs have genuine co-purchase lift (backed by deterministic bundle patterns in `seed.py`), driving cross-sell and bundling decisions?

---

## Goals

1. **Zero database drift:** Stay on PostgreSQL + pandas + NumPy (no DuckDB copy to sync or reconcile). All reads run inside one `read_snapshot(conn)` repeatable-read transaction, cached in `DashboardCache` keyed by `("insights", horizon, hub.version, time_bucket(now))` (bypassing cache when `not hub.connected`, matching `dashboard_snapshot`). *(Owner)*
2. **JSON-first charts (no Matplotlib):** FastAPI returns structured JSON series and tables; the Next.js frontend renders charts and tables using the existing frozen Direction A tokens in `globals.css`. *(Owner)*
3. **Actionable supply-chain intelligence (with lead times, margins, and forecast coverage):**
   - **Demand forecast (NumPy):** 14-day or 30-day daily revenue and order forecast using transparent OLS (`np.linalg.lstsq`) with linear trend + day-of-week seasonality, a **residual-based heuristic band** (`±1.28σ` of in-sample OLS residuals, floored at 0 — a simplified constant-width approximation that does not model parameter uncertainty or widening variance over the horizon), and a 14-day holdout backtest (`revenue_mae`, `revenue_mape_percent`, `orders_mae`). Also computes `demand_multiplier = projected_daily_orders / historical_28d_daily_orders` (clamped `[0.5, 2.5]`, default `1.0`) to scale per-SKU velocity against the forecast (baseline assumption: all SKUs scale proportionally with shop-wide demand).
   - **Supplier lead times (`products.lead_time_days`):** Persisted in PostgreSQL (`INTEGER NOT NULL DEFAULT 7 CHECK (lead_time_days > 0)`, seeded realistically by category: 5d cables/mice/keyboards, 7d desk/audio/networking, 10d printers, 14d monitors/laptops), plus an idempotent additive SQL upgrade `commercelab/data/2026-12-17-product-lead-times.sql`.
   - **Order more (Restock priority):** Active SKUs where projected `days_of_cover < lead_time_days + 7` (safety buffer), showing `available`, `lead_time_days`, `projected_units` (over selected horizon), `horizon_coverage_percent`, `days_of_cover`, `urgency` (`stockout_before_arrival` when `days_of_cover < lead_time_days`, else `order_now`), `margin_percent` (ex-VAT), `suggested_reorder_qty` (covering `lead_time_days + 30` days of projected demand), `estimated_reorder_cost` (`suggested_reorder_qty * unit_cost`), and `profit_at_risk` (`shortfall_units * (price_ex_vat - unit_cost)`).
   - **Order less (Overstock / Slow-moving):** Active SKUs where projected `days_of_cover > 90` or (`sold_28d == 0` and `available >= 10`), showing `available`, `lead_time_days`, `daily_velocity`, `days_of_cover` (`null` when velocity is 0), `margin_percent`, and `tied_up_cost` (`available * unit_cost`).
   - Summary KPIs (`restock_sku_count`, `stockout_before_arrival_count`, `total_reorder_cost`, `total_profit_at_risk`, `overstock_sku_count`, `total_tied_up_cost`, `forecast_coverage_percent`) aggregate across **all** matching SKUs, while tables display the top 12 by urgency / tied-up capital.
4. **RFM customer segmentation:** 5 mutually exclusive segments (`Champions`, `Loyal`, `New / Promising`, `At Risk`, `Hibernating / One-time`) scored from paid/fulfilled orders per `orders.customer_id`, showing customer count, customer share %, revenue, revenue share %, average order value (`segment_revenue / segment_orders`), and median days since last order.
5. **Basket affinity:** Top co-purchased active product pairs ranked by **Lift** (`>= 1.2×`, minimum `>= 5` co-orders), with `support_percent`, `confidence_percent`, `lift`, `co_orders`, and `slug` links, backed by 8 realistic deterministic bundle rules in `scripts/seed.py`.
6. **Admin-only boundary & lean footprint:**
   - Strictly behind `Admin` (declared first in the route signature before `Conn`; `401` unauthenticated, `403` customer) — exposes `unit_cost`-derived reorder costs and tied-up capital only to staff.
   - Single new FastAPI endpoint: `GET /admin/insights?horizon=14|30`.
   - One new admin page: `/admin/insights`, linked from `AdminHeader` beside `Dashboard`.

---

## Non-goals (this phase)

- **DuckDB or incremental change-capture sync.** *(Owner)*
- **Matplotlib server-rendered PNG/SVG charts.** *(Owner)*
- **Pareto / ABC product tiering.** *(Owner)*
- **Automated purchase orders or inventory mutations from `/admin/insights`.** Read-only decision intelligence for now. *(Builder)*
- **Customer PII (names, emails, addresses) in insights responses.** Aggregates only; `load_rfm_orders` reads `orders.customer_id` without joining `customers`. *(Builder)*
- **Real-time SSE streaming on `/admin/insights`.** Standard server-rendered load with horizon toggle (`14d` / `30d`); `/admin` keeps the live SSE stream, and `AdminHeader` omits `<LiveLabel>` when SSE props are not passed. *(Builder)*

---

## Anti-goals (a failure even if it works)

- **Any `unit_cost`, `estimated_reorder_cost`, `tied_up_cost`, or insights data reaching unauthenticated or `customer` sessions** (`401`/`403` enforced in both Next.js and FastAPI).
- **Float arithmetic on money.** All monetary amounts stay integer pence in SQL/pandas and exact `Decimal` strings on the wire (forecast projections rounded half-up to the penny from NumPy floats only at the final presentation boundary).
- **Breaking `scripts/seed.py` invariants, `RUN_OUT_SKUS`, or scenario SKUs.** Seed 42 must remain 100% deterministic and pass `assert_all_hold`, `test_run_out_skus`, and all scenario SKU checks (`SPOTLIGHT_SKU`, `LIMITED_SKU`, `LOW_STOCK_SKUS`, `SOLD_OUT_SKU`, `DISCONTINUED_SKU`).
- **Editing `frontend/app/globals.css`.** Frozen — reuse existing Direction A tokens only.

---

## Backend Design (`commercelab/`)

### 1. Data Loading (`commercelab/analytics/load.py` — extended in place)

Add minimal loaders (all integer pence, UTC timestamps, inside `read_snapshot(conn)`). Respect `tests/analytics/test_load.py`'s guardrail (`test_metric_loaders_never_read_customer_data`: never join `customers` or reference PII columns in metric loaders):
- `load_rfm_orders(conn, *, as_of: datetime) -> pd.DataFrame`: paid/fulfilled orders (`o.id`, `o.customer_id`, `o.created_at`, `net_pence = (o.total * 100)::bigint - coalesce(succeeded_refunds_pence, 0)`) where `o.created_at < as_of` and succeeded refunds are filtered by `r.status = 'succeeded' AND r.updated_at <= as_of`. *(Intentional revenue distinction: RFM Monetary is net of succeeded refunds so refunded orders do not inflate customer value, whereas Demand Forecast below models gross order demand at checkout to match `/admin` dashboard revenue.)*
- `load_order_products(conn, *, as_of: datetime) -> pd.DataFrame`: distinct `(order_id, product_id, sku, product_name, slug, category)` from `order_items` joined to `orders` (`status IN ('paid', 'fulfilled') AND o.created_at < as_of`) and `products` (`p.active = true`).
- `load_daily_sales(conn, *, start: datetime, end: datetime) -> pd.DataFrame`: gross paid/fulfilled orders (`o.created_at`, `(o.total * 100)::bigint`) in `[start, end)` using London-midnight boundaries (`windows.py`).
- `load_supply_chain(conn, *, since_28d: datetime, as_of: datetime) -> pd.DataFrame`: active products with `product_id`, `sku`, `name`, `slug`, `category`, `price_pence = (p.price * 100)::bigint`, `unit_cost_pence = (p.unit_cost * 100)::bigint`, `lead_time_days`, `available`, and `sold_28d` (sale movements where `since_28d <= created_at < as_of`).

### 2. Pure Analytics Module (`commercelab/analytics/insights.py` — 1 new module)

1. **`compute_rfm(orders_df, *, as_of) -> dict`:**
   - Groups paid/fulfilled orders by `customer_id`: `recency_days = max(0, (as_of - max(created_at)).days)`, `frequency = count(order_id)`, `monetary_pence = max(0, sum(net_pence))`. (Fully refunded paid orders stay in `frequency` with `monetary = 0`.)
   - **Tie-safe scoring (1–5):**
     - `F` uses explicit deterministic frequency tiers (`1 -> 1`, `2 -> 2`, `3 -> 3`, `4..5 -> 4`, `6+ -> 5`) so the ~63% one-time buyers never get inflated into `Loyal`/`Champions` by quantile ties.
     - `R` and `M` use `np.ceil(5 * rank(method="average") / n)` (descending for `R` so fewer days = score 5; ascending for `M`). When `n < 5`, `R` defaults to `5` if `recency_days <= 30` else `3` if `<= 90` else `1`, and `M` uses the same rank formula (capped `1..5`).
   - Mutually exclusive segments (fixed display order):
     - `Champions`: `R >= 4 and F >= 4 and M >= 4`
     - `Loyal`: `F >= 3 and R >= 3`
     - `New / Promising`: `R >= 4 and F <= 2`
     - `At Risk`: `R <= 2 and (F >= 3 or M >= 4)`
     - `Hibernating / One-time`: all remaining
   - Per-segment output: `segment`, `customer_count`, `customer_share_percent`, `revenue`, `revenue_share_percent`, `avg_order_value` (`segment_revenue / segment_total_orders`, `"0.00"` when 0), `median_recency_days` (`float | None`, `None` when empty).
   - Empty shop → 5 zeroed segments cleanly.

2. **`compute_basket_affinity(order_products_df, *, min_co_orders=5, min_lift=1.2, limit=12) -> list[dict]`:**
   - Counts total distinct orders `N` and per-product order frequency `count(A)`.
   - Self-joins distinct `(order_id, product_id)` pairs with `product_a < product_b`, counts `co_orders`.
   - Filters `co_orders >= min_co_orders`.
   - Computes `support_percent = 100 * co_orders / N`, `confidence_a_to_b = 100 * co_orders / count(A)`, `confidence_b_to_a = 100 * co_orders / count(B)`, and `lift = (co_orders * N) / (count(A) * count(B))`.
   - Picks the stronger direction (`A -> B` where `confidence_a_to_b > confidence_b_to_a`, tie-breaking by `sku_a < sku_b`), filters `lift >= min_lift`, sorts by `(-lift, -co_orders, sku_a, sku_b)`, takes top `limit`.
   - Exposes `anchor_sku`, `anchor_name`, `anchor_slug`, `companion_sku`, `companion_name`, `companion_slug`, `co_orders`, `support_percent`, `confidence_percent`, `lift` (no internal `product_id`).

3. **`compute_demand_forecast(daily_orders_df, *, as_of, horizon_days: Literal[14, 30]) -> dict`:**
   - Uses London DST-safe date arithmetic: `today_london = as_of.astimezone(LONDON).date()`, `end_day = today_london - timedelta(days=1)` (last full day), `window_start = today_london - timedelta(days=180)`.
   - Grid starts at `max(window_start, first_order_london_day)` through `end_day` so young shops aren't skewed by 180 leading zero days.
   - Design matrix `X`: `[1, t, dow_0, ..., dow_5]` (intercept + linear day index `t` + 6 weekday dummies, Sunday baseline).
   - Fits `np.linalg.lstsq(X, y, rcond=None)` when `n >= 8` days (`df_resid = n - 8`; `sigma = sqrt(sum(resid^2) / max(1, df_resid))` when `n > 8`, else `0.0`).
   - Short-history fallback: when `1 <= n < 8`, projects the daily mean with `sigma = 0`; when `n == 0`, projects zeros.
   - **Backtest:** When `n >= 28` days, holds out the last 14 full days, fits on earlier days, and computes `revenue_mae` (`Decimal` string), `revenue_mape_percent` (`float | None`, `None` if all holdout days had 0 revenue), and `orders_mae` (`float | None`, rounded to 1 decimal place). All three are `None` when `n < 28`.
   - **Forward projection (`horizon_days`):** For each future London date (`today_london .. today_london + horizon_days - 1`), computes `mid = max(0, pred)`, `low = max(0, mid - 1.28 * sigma)`, `high = max(0, mid + 1.28 * sigma)` (guaranteed `0 <= low <= mid <= high`). **Model limitation:** this is a constant-width residual-based heuristic band, not a formal prediction interval (it does not account for parameter uncertainty or increasing uncertainty over the horizon), and is labelled accordingly in the UI. Rounded half-up to pence (`Decimal` strings) for revenue and integers for orders.
   - Also returns the last 30 actual daily points (`date`, `revenue`, `orders`) so the chart plots actuals → forecast seamlessly.

4. **`compute_supply_chain(stock_df, *, horizon_days: Literal[14, 30], demand_multiplier: float = 1.0, safety_buffer_days=7, target_cover_days=30, overstock_threshold_days=90, limit=12) -> dict`:**
   - **Margins (ex-VAT, matching `domain/pricing.py`):** `price_ex_vat_pence = price_pence - vat_included_pence(price_pence)`, `unit_margin_pence = price_ex_vat_pence - unit_cost_pence`, `margin_percent = round(100 * unit_margin_pence / price_ex_vat_pence, 1)` (0.0 if `price_ex_vat_pence <= 0`).
   - **Forecast-adjusted velocity & coverage** *(baseline assumption: applies the shop-wide `demand_multiplier` uniformly across all SKUs rather than per-SKU seasonality or price elasticity)*:
     - `projected_daily_rate = (sold_28d / 28.0) * demand_multiplier`.
     - `projected_units = ceil(projected_daily_rate * horizon_days)` (0 when `sold_28d == 0`).
     - `days_of_cover = available / projected_daily_rate` when `projected_daily_rate > 0`, else `None`.
     - `horizon_coverage_percent = min(100.0, 100.0 * available / projected_units)` when `projected_units > 0`, else `100.0`.
     - `shortfall_units = max(0, projected_units - available)`.
     - `profit_at_risk = Decimal(shortfall_units * max(0, unit_margin_pence)) / 100`.
   - **`order_more` (Restock priority):** `sold_28d > 0` and `days_of_cover < lead_time_days + safety_buffer_days`.
     - `urgency = "stockout_before_arrival"` when `days_of_cover < lead_time_days` else `"order_now"`.
     - `suggested_reorder_qty = max(1, ceil((lead_time_days + target_cover_days) * projected_daily_rate) - available)`.
     - `estimated_reorder_cost = Decimal(suggested_reorder_qty * unit_cost_pence) / 100`.
     - Sorted by `(urgency != "stockout_before_arrival", days_of_cover, -profit_at_risk, sku)`, top `limit`.
   - **`order_less` (Overstock / Slow-moving):** `(sold_28d > 0 and days_of_cover > overstock_threshold_days)` or `(sold_28d == 0 and available >= 10)`.
     - `tied_up_cost = Decimal(available * unit_cost_pence) / 100`.
     - Sorted by `(-tied_up_cost, -available, sku)`, top `limit`.
   - **Summary KPIs (across all matching SKUs):** `restock_sku_count`, `stockout_before_arrival_count`, `total_reorder_cost`, `total_profit_at_risk`, `overstock_sku_count`, `total_tied_up_cost`, and `forecast_coverage_percent` (`100 * sum(min(available, projected_units)) / sum(projected_units)` across active selling SKUs, `100.0` when projected demand is 0).

### 3. Seed Co-Purchase Rules (`scripts/seed.py`)

Add 8 deterministic bundle affinities (70% attach probability when an order has `>= 2` lines, replacing remaining slots *within* `n_lines`, deduplicated against already-picked SKUs, and skipping any companion SKU that is frozen with `available == 0`; never referencing `RUN_OUT_SKUS`, `LIMITED_SKU`, `LOW_STOCK_SKUS`, `SOLD_OUT_SKU`, or `DISCONTINUED_SKU`):

| Anchor SKU | Companion SKUs |
|---|---|
| `AS-U27-SLV` (27" 4K USB-C Monitor) | `LM-BEAM-BLK` (Monitor Light Bar), `TS-ARM1-BLK` (Monitor Arm) |
| `HD-QUILL-GRY` (Quill Wireless Keyboard) | `HD-REST-GRY` (Wrist Rest), `HD-FELT-GRY` (Felt Desk Mat) |
| `TS-T75-GRY` (T75 Mechanical Keyboard) | `HD-REST-GRY` (Wrist Rest), `KS-P5-BLK` (Precision Mouse) |
| `VD-P14-GRY` (Pro 14 Laptop) | `CD-D12-GRY` (USB-C Dock), `TS-LS1-SLV` (Laptop Stand) |
| `FN-L14-GRY` (L14 14" Laptop) | `MR-T4-GRY` (Travel USB-C Hub), `KS-GLIDE-BLU` (Travel Mouse) |
| `WD-P3-BLK` (P3 Ink Tank Printer) | `WD-INK3-CMY` (Colour Ink Bottle Set) |
| `WD-L1-WHT` (L1 Mono Laser Printer) | `WD-TNR1-BLK` (Black Toner) |
| `VD-KEYS-SLV` (Studio Keyboard) | `VD-MOUSE-SLV` (Studio Mouse) |

### 4. API & Caching (`commercelab/analytics/dashboard.py`, `commercelab/api/models.py`, `routes/admin.py`)

- Generalize `DashboardCache` value typing (`Any` / generic) while preserving its class name and existing tests.
- Add `insights_snapshot(conn, cache, hub, *, horizon_days, now)` using cache key `("insights", horizon_days, hub.version, time_bucket(now))` and bypassing cache when `not hub.connected`.
- Add **one new route** in `commercelab/api/routes/admin.py`:
  - `GET /admin/insights` (`_: Admin` first, `conn: Conn`, `hub: Hub`, `cache: Cache`, `horizon: Annotated[Literal[14, 30], Query()] = 14`) → `InsightsOut`.
- Regenerate `openapi.json` and `frontend/lib/api-types.ts`.

---

## Frontend UI (`frontend/` — `globals.css` frozen)

1. **`frontend/lib/admin-api.ts`:**
   - Add optional `nextPath = "/admin"` parameter to `requireAdminSession`, `adminToken`, and `adminGet` (default `"/admin"` keeps all existing callers/tests unchanged) so expired sessions on `/admin/insights` redirect to `/sign-in?next=%2Fadmin%2Finsights`.
2. **`AdminHeader` (`frontend/components/admin/admin-header.tsx`):**
   - Make `status` and `updatedAt` optional (render `<LiveLabel>` only when provided — never fake `"Live"` on `/admin/insights`), move `ml-auto` onto the right-hand controls group so layout stays aligned, and add a 2-link nav (`Dashboard` → `/admin`, `Insights` → `/admin/insights`) highlighting the active route via `usePathname()`.
3. **`/admin/insights` (`frontend/app/admin/insights/page.tsx`):**
   - `export const dynamic = "force-dynamic";`, guarded by `requireAdminSession("/admin/insights")` (HTTP `403` for customers).
   - Normalizes `?horizon=` to `14 | 30` (default `14`, never forwarding garbage to FastAPI).
   - Fetches `adminGet<Insights>("/admin/insights", { horizon: String(horizon) }, "/admin/insights")` server-side (zero new `/api/admin/*` routes needed!).
   - Renders:
     - Top bar with `14 days` / `30 days` toggle + 4 headline KPIs (Projected revenue, Projected orders, SKUs to restock + est. reorder cost, Overstock SKUs + tied-up capital).
     - **Demand Forecast** SVG chart (30d solid actuals → dashed projection + shaded residual heuristic band, explicitly labelled as a residual-based approximation) + backtest MAE/MAPE caption.
     - **Supply Chain** side-by-side tables: **Order more (Restock priority)** and **Order less (Overstock / Slow-moving)**, linking SKUs to `/p/[slug]`.
     - **Customer Segments (RFM)** share bar + 5-segment breakdown table.
     - **Basket Affinity ("Bought together")** ranked pairs table with co-orders, confidence %, and lift badge.

---

## Testing & Verification

- **Backend (`pytest`):**
  - `tests/analytics/test_insights.py`: unit tests for `compute_rfm` (empty, single customer, 63% `freq=1` ties, net-of-refunds monetary, 5-segment mapping), `compute_basket_affinity` (lift math, thresholds, deterministic tie-break), `compute_demand_forecast` (linear + weekday recovery, `0 <= low <= mid <= high`, short-history `< 8` / `< 28` / empty fallbacks, London DST windowing, `demand_multiplier` clamping), and `compute_supply_chain` (forecast-adjusted velocity via `demand_multiplier`, `lead_time_days` + `safety_buffer_days` cutoffs, `stockout_before_arrival` vs `order_now` urgency, ex-VAT `margin_percent`, `profit_at_risk`, `horizon_coverage_percent`, `forecast_coverage_percent`, zero-velocity overstock, and summary totals across all matching SKUs).
  - `tests/api/test_admin_routes.py`: add `("GET", "/admin/insights", None)` to `test_customer_jwt_forbidden_on_every_admin_route` (`403` for customer, `401` for forged), plus admin `200` on seed 42 (asserting non-empty forecast, supply-chain restock/overstock, 5 RFM segments, and basket affinity pairs with `lift >= 1.5`) and `422` on invalid `horizon`.
  - `tests/scripts/test_seed.py`: seed 42 remains deterministic and passes `assert_all_hold` + `RUN_OUT_SKUS` + all scenario SKU checks.
- **Frontend:**
  - `npm test`, `npm run typecheck`, `npm run lint`, `git diff frontend/app/globals.css` empty.
  - Playwright E2E (Desktop Chrome): admin navigates from `/admin` to `/admin/insights`, toggles `14d` ↔ `30d`, verifies Forecast, Order more / Order less, RFM, and Basket Affinity; signed-in customer hitting `/admin/insights` gets HTTP `403` ("Staff access only").
