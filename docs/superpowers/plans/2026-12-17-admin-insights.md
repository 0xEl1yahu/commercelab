# Admin Insights Implementation Plan

**Goal**

Deliver `/admin/insights` backed by PostgreSQL + pandas + NumPy with:
1. **NumPy Demand Forecast & Supply-Chain Intelligence** (14d/30d OLS trend + weekday forecast with residual heuristic band & backtest, supplier `lead_time_days`, forecast-adjusted velocity, ex-VAT margins, `profit_at_risk`, `Order more` vs `Order less`, and `forecast_coverage_percent`).
2. **RFM Customer Segments** (5 tie-safe segments on net-of-refunds paid/fulfilled spend, zero PII).
3. **Basket Affinity ("Bought together")** (co-purchase lift ranked pairs backed by 8 deterministic bundle rules in `scripts/seed.py`).

**Architecture**

Zero database drift (PostgreSQL remains the sole source of truth). One new column `products.lead_time_days`, one new pure analytics module `commercelab/analytics/insights.py`, one new admin endpoint `GET /admin/insights?horizon=14|30` cached in `DashboardCache` (bypassing cache when `not hub.connected`), and one new admin Server Component page `/admin/insights` linked from `AdminHeader` (no new Next.js `/api/admin/*` route handlers, `frontend/app/globals.css` frozen).

**Tech stack**

PostgreSQL 17, psycopg 3, pandas, NumPy, FastAPI, Pydantic, pytest, Next.js 16, Vitest, and Playwright (Desktop Chrome).

**Spec**

[Admin insights design](../specs/2026-12-17-admin-insights-design.md)

---

## Global constraints

- **`frontend/app/globals.css` is frozen.** Do not edit it; reuse existing Direction A tokens only.
- **Admin-only cost & margin boundary:** `GET /admin/insights` declares `Admin` first before `Conn` (`401` unauthenticated/forged, `403` customer JWT). No `unit_cost`, `estimated_reorder_cost`, `tied_up_cost`, or `profit_at_risk` ever reaches non-admin requests.
- **No customer PII in metric loaders:** `load_rfm_orders` reads `orders.customer_id` without joining `customers` (preserving `tests/analytics/test_load.py::test_metric_loaders_never_read_customer_data`).
- **Exact money:** Integer pence in SQL/pandas, exact `Decimal` strings on the wire (NumPy forecast floats rounded half-up to pence only at presentation).
- **Explicit model caveats in UI:** Forecast band is labelled as a constant-width residual-based heuristic approximation (`±1.28σ`), not a formal prediction interval; supply-chain scaling documents the uniform shop-wide `demand_multiplier` baseline assumption.
- **Desktop Chrome only** for E2E verification (no phone screenshots).
- **Commits, pushes, and merges happen only when the owner asks.**

---

## Review focus

| Failure or boundary | Owning test |
|---|---|
| Customer JWT or forged token accesses `GET /admin/insights` (cost/margin leak) | `tests/api/test_admin_routes.py::test_customer_jwt_forbidden_on_every_admin_route` |
| `load.py` metric loader references `customers` / PII | `tests/analytics/test_load.py::test_metric_loaders_never_read_customer_data` |
| Seed co-purchase rules break `RUN_OUT_SKUS`, scenario SKUs, or determinism | `tests/scripts/test_seed.py` (`assert_all_hold`, `test_run_out_skus`, determinism) |
| Idempotent `2026-12-17-product-lead-times.sql` upgrade fails on double run | `tests/data/test_schema.py::test_product_lead_times_upgrade_is_idempotent` |
| RFM quantile ties misclassify 63% `freq=1` buyers as Loyal/Champions | `tests/analytics/test_insights.py::test_rfm_frequency_tiers_keep_one_time_buyers_out_of_loyal` |
| OLS forecast produces negative `mid`, `NaN` on short history (`n <= 8`), or DST drift | `tests/analytics/test_insights.py::test_forecast_short_history_and_non_negative_bounds` |
| Supply-chain urgency/margins/reorder math wrong under `demand_multiplier` + `lead_time_days` | `tests/analytics/test_insights.py::test_supply_chain_lead_time_margins_and_forecast_coverage` |
| Customer visiting `/admin/insights` gets redirect loop instead of HTTP `403` | `frontend/e2e/accounts.spec.ts` |

---

## File map

| Area | Modify or reuse | Create |
|---|---|---|
| Schema, upgrade, seed | `commercelab/data/db.sql`, `scripts/check_shop_schema.py`, `scripts/seed.py` | `commercelab/data/2026-12-17-product-lead-times.sql` |
| Analytics & API | `commercelab/analytics/load.py`, `dashboard.py`, `commercelab/api/models.py`, `routes/admin.py`, `openapi.json` | `commercelab/analytics/insights.py` |
| Frontend (`globals.css` frozen) | `frontend/lib/admin-api.ts`, `types.ts`, `api-types.ts`, `frontend/components/admin/admin-header.tsx` | `frontend/app/admin/insights/page.tsx`, `frontend/components/admin/forecast-chart.tsx` |
| Tests & docs | `tests/data/test_schema.py`, `tests/scripts/test_check_shop_schema.py`, `tests/scripts/test_seed.py`, `tests/api/test_admin_routes.py`, `frontend/lib/admin-api.test.ts`, `frontend/e2e/admin.spec.ts`, `frontend/e2e/accounts.spec.ts`, `docs/architecture.md`, `README.md` | `tests/analytics/test_insights.py` |

---

## Freeze the schema, seed bundles, and HTTP contract

**Files and interfaces**

- `commercelab/data/db.sql`: add `lead_time_days INTEGER NOT NULL DEFAULT 7 CHECK (lead_time_days > 0)` to `products`.
- `commercelab/data/2026-12-17-product-lead-times.sql`: idempotent transactional upgrade adding `lead_time_days` (`DEFAULT 7`, `CHECK (lead_time_days > 0)`) and backfilling category lead times (only when column did not yet exist).
- `scripts/check_shop_schema.py`: add `"lead_time_days"` to `REQUIRED_COLUMNS[("public", "products")]`.
- `scripts/seed.py`:
  - Set `lead_time_days` by category (`cables/mice/keyboards: 5`, `desk/audio/networking: 7`, `printers: 10`, `monitors/laptops: 14`).
  - Add 8 deterministic co-purchase bundle rules (70% attach probability within `n_lines >= 2`, deduplicated, skipping frozen/zero-available SKUs, never referencing `RUN_OUT_SKUS` or scenario SKUs).
- `commercelab/api/models.py`: add `InsightsOut` and its nested schemas (`ForecastOut`, `ForecastActualPointOut`, `ForecastPointOut`, `ForecastBacktestOut`, `SupplyChainOut`, `RestockSkuOut`, `OverstockSkuOut`, `RfmOut`, `RfmSegmentOut`, `BasketAffinityPairOut`).
- `commercelab/api/routes/admin.py`: declare `GET /admin/insights?horizon=14|30` (with `_: Admin` first).
- Regenerate `openapi.json` and `frontend/lib/api-types.ts`.

- [x] Add red tests in `tests/data/test_schema.py` (`lead_time_days > 0` check + idempotent upgrade) and `tests/scripts/test_check_shop_schema.py` (`products.lead_time_days`).
- [x] Implement `db.sql`, `2026-12-17-product-lead-times.sql`, `check_shop_schema.py`, `seed.py` lead times + 8 bundle rules, `models.py`, and route declaration.
- [x] Export `openapi.json` and `frontend/lib/api-types.ts`. Run `pytest -q tests/data tests/scripts tests/api/test_openapi_export.py`.

---

## Build pure analytics engines (RFM, Basket Affinity, Forecast, Supply Chain)

**Files and interfaces**

- `commercelab/analytics/load.py`: add `load_rfm_orders`, `load_order_products`, `load_daily_sales`, `load_supply_chain` (all integer pence, London-midnight safe where windowed, zero joins to `customers`).
- `commercelab/analytics/insights.py`:
  - `compute_rfm(orders_df, *, as_of) -> dict` (explicit `F` tiers `1..5`, `R`/`M` rank-percentile, net-of-refunds monetary, 5 segments, empty-shop safe).
  - `compute_basket_affinity(order_products_df, *, min_co_orders=5, min_lift=1.2, limit=12) -> list[dict]` (lift, confidence, support, deterministic direction & tie-break, `slug` included, no `product_id`).
  - `compute_demand_forecast(daily_orders_df, *, as_of, horizon_days: Literal[14, 30]) -> dict` (London DST-safe grid, OLS trend + weekday dummies via `np.linalg.lstsq`, `0 <= low <= mid <= high` residual heuristic band, 14d holdout backtest, short-history `< 8` / `< 28` / empty fallbacks, `demand_multiplier` clamped `[0.5, 2.5]`).
  - `compute_supply_chain(stock_df, *, horizon_days, demand_multiplier, safety_buffer_days=7, target_cover_days=30, overstock_threshold_days=90, limit=12) -> dict` (ex-VAT `margin_percent`, `projected_units`, `horizon_coverage_percent`, `days_of_cover`, `stockout_before_arrival` vs `order_now`, `suggested_reorder_qty`, `estimated_reorder_cost`, `profit_at_risk`, `order_less` with `tied_up_cost`, and shop-wide summary KPIs across all matching SKUs).

- [x] Write red unit tests in `tests/analytics/test_insights.py` covering every formula, edge case, and fallback.
- [x] Implement `load.py` loaders and `insights.py`. Run `pytest -q tests/analytics` and confirm all pass (including `test_metric_loaders_never_read_customer_data`).

---

## Wire `GET /admin/insights` with caching and admin role enforcement

**Files and interfaces**

- `commercelab/analytics/dashboard.py`: generalize `DashboardCache` value typing (`Any`), add `insights_snapshot(conn, cache, hub, *, horizon_days, now) -> InsightsOut` using `read_snapshot(conn)`, cache key `("insights", horizon_days, hub.version, time_bucket(now))`, and `if not hub.connected: return build()`.
- `commercelab/api/routes/admin.py`: connect `GET /admin/insights` to `insights_snapshot`.

- [x] Add `("GET", "/admin/insights", None)` to `test_customer_jwt_forbidden_on_every_admin_route` in `tests/api/test_admin_routes.py` plus admin `200` on seed 42 (verifying 5 RFM segments, lift `>= 1.5` bundle pairs, forecast points, restock/overstock SKUs, no PII) and `422` on invalid `horizon`.
- [x] Implement `insights_snapshot` and route wiring; run full `pytest -q` and `ruff check .`.

---

## Build `/admin/insights` UI and header navigation (`globals.css` frozen)

**Files and interfaces**

- `frontend/lib/admin-api.ts`: add optional `nextPath = "/admin"` to `requireAdminSession`, `adminToken`, and `adminGet`.
- `frontend/lib/types.ts`: export `Insights = Schemas["InsightsOut"]` (and nested helper aliases).
- `frontend/components/admin/admin-header.tsx`: make `status` and `updatedAt` optional (render `<LiveLabel>` only when provided), move `ml-auto` to right-hand controls, add `Dashboard` (`/admin`) and `Insights` (`/admin/insights`) links highlighted via `usePathname()`.
- `frontend/components/admin/forecast-chart.tsx`: clean SVG chart plotting 30d solid actuals → dashed projection + shaded residual heuristic band, explicitly labelled as a residual-based approximation.
- `frontend/app/admin/insights/page.tsx`: `export const dynamic = "force-dynamic"`, `requireAdminSession("/admin/insights")`, normalize `?horizon=` to `14 | 30`, server-fetch `adminGet<Insights>("/admin/insights", { horizon: String(horizon) }, "/admin/insights")`, render KPI strip, Demand Forecast, Supply Chain (`Order more` with urgency badges + margins + profit at risk, `Order less` with tied-up cost), RFM Segments, and Basket Affinity.

- [x] Add unit test in `frontend/lib/admin-api.test.ts` for `requireAdminSession("/admin/insights")` redirect.
- [x] Implement UI files using only existing `globals.css` tokens; run `npm test`, `tsc --noEmit`, `npm run lint`, and confirm `git diff frontend/app/globals.css` is empty.

---

## End-to-end verification, docs, and merge gate

- Extend `frontend/e2e/admin.spec.ts` (navigate from `/admin` to `/admin/insights`, toggle `14 days` ↔ `30 days`, verify Forecast, Order more, Order less, RFM, and Basket Affinity) and `frontend/e2e/accounts.spec.ts` (signed-in customer hitting `/admin/insights` gets HTTP `403` "Staff access only").
- Update `docs/architecture.md` and `README.md` (including `2026-12-17-product-lead-times.sql` upgrade note).
- Run full backend + frontend verification (`pytest -q`, `ruff check .`, `npm test`, `npm run typecheck`, `npm run lint`, Playwright `admin.spec.ts` + `accounts.spec.ts`), confirm `globals.css` untouched, and report to owner for merge approval.
