# Admin Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A signed-in, read-only admin dashboard at `/admin` (layout A) whose figures Python computes with pandas and NumPy, which updates within about a second of a committed change and can be filtered by category and date range, plus a realistic seed that ends yesterday and a one-off Docker reseed script.

**Architecture:** Better Auth (in Next.js, tables in the shop's PostgreSQL) signs admins in and issues short-lived EdDSA JWTs. The Next.js server forwards them to new FastAPI `/admin/*` routes, which verify them against Better Auth's JWKS. Statement-level triggers `NOTIFY shop_activity`. One `LISTEN` connection per API process bumps a data version and fans it out over SSE. Next.js relays the stream, and the page refetches one dashboard snapshot per change.

**Tech Stack:** FastAPI, psycopg 3 (sync pool and one async LISTEN connection), pandas, NumPy, PyJWT[crypto]; Next.js 16.4.6, React 19.3.1, better-auth 1.7.28, pg 8.23.1; Playwright 1.65.1, vitest 5.1.1, pytest.

**Spec:** `docs/superpowers/specs/2026-11-24-admin-dashboard-design.md`. Read it with this plan; the metric definitions there are normative.

## Global Constraints

- Read-only: no admin route or page writes shop data.
- No admin figure, `unit_cost` or margin in any public route's schema or any unauthenticated response.
- No arithmetic on money in TypeScript. The frontend formats the strings the API returns. Turning series values into SVG coordinates is drawing and is allowed.
- Money: `Decimal` in Python, a string in JSON; inside analytics, integer pence (`bigint`), never floats.
- VAT comes only from `commercelab.domain.pricing.vat_included`.
- Day boundaries are `Europe/London`; the database stays UTC.
- Ranges: `today`, `7d`, `30d` (default), `90d`, `ytd`. An unknown `range` or `category` → 422.
- JWT: algorithm pinned to `EdDSA`; `exp`, `iss`, `aud` checked; lifetime 15 minutes; the browser never holds it.
- Sign-up is disabled; accounts only via `frontend/scripts/create-admin.ts`. Passwords come from a prompt or the `ADMIN_PASSWORD` env var, never argv.
- No customer names, emails or phones in any admin response.
- Seed: same `(seed, end_date)` → identical rows. The default end date is yesterday (London) at 23:59, and the start is ten months earlier.
- Next.js may connect to PostgreSQL **only** for Better Auth's tables. Enforced by roles: Next.js connects as `commercelab_auth` (schema `auth` only), FastAPI as `commercelab_api` (schema `public` only, no DDL); DDL, seed and tests run as the owner.
- Test first: watch each test fail, then pass. Commits only when the owner asks. This plan's "Commit" steps mean "stage, and commit if the owner has said to".
- Shop copy rules (AGENTS.md): short, plain, confident; it promises only what the system does.
- Colours via tokens only (the `no-literal-colours` lint rule applies to admin components too).

## Review Focus

1. **A freshly seeded database has nothing "today".** The `today` range must render zeros and "—", never `NaN`, a 500 or a crashed chart. Covered: `test_empty_window_has_zero_figures_and_no_percentages` (Task 5), `formatChange(null)` (Task 10).
2. **The session expires while the page is open.** A refetch or the stream gets 401, and the page must go to `/admin/sign-in`, not sit on stale figures labelled "Live". Covered: `useLiveDashboard` 401 test (Task 10), e2e `expired session redirects` (Task 11).
3. **The LISTEN connection drops** (PostgreSQL restart, `pg_terminate_backend`). The hub must reconnect and bump the version, so open pages refetch what they missed. Covered: `test_hub_reconnects_and_bumps_after_connection_loss` (Task 7).
4. **`reset_db` drops the `jwks` table**, so Better Auth signs with a new key the API has never seen. The verifier must refetch the JWKS on an unknown `kid`, not answer 401 forever. Covered: `test_unknown_kid_refetches_jwks_once` (Task 6).
5. **A hand-typed URL** like `/admin?category=Monitors&range=week` must fall back to All / 30 days in the UI rather than show an error page. The API itself still 422s. Covered: `parseAdminParams` tests (Task 10).

---

## File Structure

| Path | Responsibility |
|---|---|
| `commercelab/data/db.sql` | + Better Auth tables, `notify_shop_activity()` and its four triggers |
| `commercelab/data/roles.sql` | Idempotent creation of `commercelab_api` and `commercelab_auth` |
| `scripts/check_shop_schema.py` | + require the auth tables |
| `scripts/seed.py` | End date, timeline, realistic patterns, addresses |
| `scripts/reset_db.py` | `--end-date` passthrough |
| `commercelab/config.py` | + `auth_jwks_url`, `auth_issuer`, `auth_audience` |
| `commercelab/analytics/windows.py` | `Range`, `Window`, `windows_for` |
| `commercelab/analytics/load.py` | SQL → DataFrames (pence) |
| `commercelab/analytics/metrics.py` | Pure pandas/NumPy functions, one per panel |
| `commercelab/analytics/dashboard.py` | `build_dashboard`, `DashboardCache` |
| `commercelab/analytics/live.py` | `ActivityHub` (LISTEN loop, version, fan-out) |
| `commercelab/api/admin_auth.py` | `TokenVerifier`, `AdminPrincipal`, `require_admin` |
| `commercelab/api/routes/admin.py` | `GET /admin/dashboard`, `GET /admin/events` |
| `commercelab/api/models.py` | + `DashboardOut` and its parts |
| `commercelab/main.py` | + admin router, hub task in lifespan |
| `frontend/lib/auth-config.ts` | `createAuth(env)`, no `server-only` (script and app share it) |
| `frontend/lib/auth.ts` | `server-only` singleton `auth` |
| `frontend/lib/auth-client.ts` | browser client with `usernameClient()` |
| `frontend/lib/admin-api.ts` | `server-only`: token, `adminGet`, `adminStream` |
| `frontend/lib/admin-params.ts` | URL → `{category, range}` |
| `frontend/lib/admin-format.ts` | change, percent, relative-time formatting |
| `frontend/app/api/auth/[...all]/route.ts` | Better Auth handler |
| `frontend/app/api/admin/dashboard/route.ts`, `…/events/route.ts` | Session-checked relays |
| `frontend/app/admin/sign-in/page.tsx`, `frontend/app/admin/page.tsx` | Pages |
| `frontend/components/admin/*` | Layout A panels and `use-live-dashboard.ts` |
| `frontend/components/shell/shop-only.tsx` | Hides shop chrome on `/admin` |
| `frontend/scripts/create-admin.ts` | Creates an admin through Better Auth's own context |
| `scripts/reseed_docker.sh` | One-off Compose reseed |
| `compose.yaml`, `.env.example` | New settings |

---

### Task 1: Schema — auth tables, activity triggers, schema check

**Files:**
- Modify: `commercelab/data/db.sql`, `scripts/check_shop_schema.py`, `frontend/package.json`
- Create: `frontend/lib/auth-config.ts`, `frontend/lib/auth.ts`
- Test: `tests/data/test_schema.py`, `tests/data/test_activity_notify.py`, `tests/scripts/test_check_shop_schema.py`

**Interfaces:**
- Produces: tables `"user"` (with the username plugin's `username`, `displayUsername`), `session`, `account`, `verification`, `jwks`. The trigger function `notify_shop_activity()` sends `pg_notify('shop_activity', '')`. `createAuth(env: AuthEnv): Auth` where `AuthEnv = { databaseUrl: string; secret: string; baseUrl: string }`.

- [ ] **Step 1: Install** `better-auth@1.7.28 pg@8.23.1` and dev `@types/pg@8.23.1` in `frontend/` (exact versions, `npm i -E`).
- [ ] **Step 2: Write `createAuth(env)` in `frontend/lib/auth-config.ts`.** Use a `pg` `Pool`, `emailAndPassword: { enabled: true, disableSignUp: true }`, plugins `username()`, `jwt({ jwt: { expirationTime: "15m", issuer: env.baseUrl, audience: env.baseUrl } })`, `nextCookies()`. Relative imports only, so the Node script in Task 9 can load it. `lib/auth.ts` (`import "server-only"`) exports `auth = createAuth({ databaseUrl: process.env.DATABASE_URL, secret: process.env.BETTER_AUTH_SECRET, baseUrl: process.env.BETTER_AUTH_URL })`, failing loudly if any is unset.
- [ ] **Step 3: Generate the DDL** with the Better Auth CLI against `lib/auth-config.ts` (PostgreSQL dialect). Paste it into `db.sql` after `refunds`, with `DROP TABLE IF EXISTS jwks, verification, account, session, "user";` added to the drop block (children first). Commit the generated SQL unchanged apart from comments.
- [ ] **Step 4: Write failing tests.**

```python
# tests/data/test_schema.py
def test_auth_tables_exist(conn):
    rows = conn.execute("SELECT relname FROM pg_class WHERE relkind='r' AND relname = ANY(%s)",
                        [["user", "session", "account", "verification", "jwks"]]).fetchall()
    assert {r[0] for r in rows} == {"user", "session", "account", "verification", "jwks"}

def test_user_has_username_column(conn):
    assert conn.execute("SELECT 1 FROM information_schema.columns "
                        "WHERE table_name='user' AND column_name='username'").fetchone()

# tests/data/test_activity_notify.py  (mark: concurrency, uses committed_db)
def test_committed_change_notifies_once(committed_db): ...
    # listener: psycopg.connect(autocommit), LISTEN shop_activity
    # writer: one transaction inserting a category, product, customer, an order, then UPDATE orders
    # assert len(list(listener.notifies(timeout=2))) == 1   (duplicates folded per transaction)
def test_rolled_back_change_does_not_notify(committed_db): ...
    # writer: same, inside transaction(force_rollback=True)
    # assert list(listener.notifies(timeout=1)) == []
@pytest.mark.parametrize("table", ["orders", "payments", "refunds", "inventory"])
def test_each_watched_table_notifies(committed_db, table): ...
def test_customers_table_does_not_notify(committed_db): ...

# tests/scripts/test_check_shop_schema.py
def test_missing_auth_table_is_reported(...)  # drop "jwks" in a rolled-back conn → "jwks" in missing_relations(conn)
```

- [ ] **Step 5: Run** `uv run pytest tests/data tests/scripts/test_check_shop_schema.py -q`. Expected: the new tests FAIL.
- [ ] **Step 6: Implement.** `CREATE FUNCTION notify_shop_activity() RETURNS trigger` (`PERFORM pg_notify('shop_activity', ''); RETURN NULL;`). Add `AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE … FOR EACH STATEMENT` triggers on `orders`, `payments`, `refunds` and `inventory`, plus `DROP FUNCTION IF EXISTS notify_shop_activity() CASCADE` in the drop block. Add the five auth tables to `check_shop_schema.TABLES`.
- [ ] **Step 7: Run** `uv run pytest -q` and `cd frontend && npm run typecheck && npm run lint`. Expected: all PASS.
- [ ] **Step 8: Commit** `feat(schema): Better Auth tables and shop_activity notifications`.

---

### Task 2: Database roles and the `auth` schema

**Files:**
- Create: `commercelab/data/roles.sql`
- Modify: `commercelab/data/db.sql`, `scripts/reset_db.py`, `scripts/check_shop_schema.py`, `tests/conftest.py`, `frontend/lib/auth-config.ts` (only if the schema needs a connection option)
- Test: `tests/data/test_roles.py`, `tests/data/test_schema.py`, `tests/scripts/test_reset_db.py`, `tests/scripts/test_check_shop_schema.py`

**Interfaces:**
- Consumes: Task 1's auth tables and triggers.
- Produces: the roles `commercelab_api` and `commercelab_auth` (cluster-wide; `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE`, no password), created idempotently by `roles.sql`. Schema `auth` holds `"user"`, `session`, `account`, `verification`, `jwks`. `ALTER ROLE commercelab_auth SET search_path = auth`, so Better Auth's unqualified queries need no config change. `reset_db.apply_schema(conn)` runs `roles.sql` then `db.sql`; `conftest.database_url` and the reseed script (Task 13) do the same. Constants `API_ROLE = "commercelab_api"` and `AUTH_ROLE = "commercelab_auth"` live in `commercelab/data/db.py`.
- Grants, all in `db.sql` after the tables (exactly the spec's "Database roles" table):
  - `commercelab_api`: `USAGE` on schema `public`; `SELECT, INSERT, UPDATE, DELETE` on all `public` tables; `SELECT` on `product_availability`; `USAGE, SELECT` on all `public` sequences. Nothing on schema `auth`.
  - `commercelab_auth`: `USAGE` on schema `auth`; `SELECT, INSERT, UPDATE, DELETE` on the five auth tables. Nothing on `public` tables.
  - `REVOKE ALL ON SCHEMA auth FROM PUBLIC`.

- [ ] **Step 1: Write the failing tests** (`tests/data/test_roles.py`; each inside the rolled-back `conn`, using `SET LOCAL ROLE`):

```python
def test_auth_role_cannot_read_shop_tables(conn):
    conn.execute("SET LOCAL ROLE commercelab_auth")
    with pytest.raises(errors.InsufficientPrivilege): conn.execute("SELECT 1 FROM orders")
@pytest.mark.parametrize("table", ["orders", "customers", "order_addresses", "products", "payments"])
def test_auth_role_is_denied_every_shop_table(conn, table): ...
@pytest.mark.parametrize("table", ['auth."user"', "auth.jwks", "auth.account", "auth.session"])
def test_api_role_cannot_read_auth_tables(conn, table):          # InsufficientPrivilege
def test_auth_role_finds_its_tables_unqualified(conn):           # SET LOCAL ROLE commercelab_auth; SELECT count(*) FROM "user" → 0
def test_auth_role_can_write_its_tables(conn):                   # INSERT into "user" … RETURNING id succeeds
def test_api_role_can_checkout(conn):                            # make_shop(conn) as owner, then SET LOCAL ROLE commercelab_api,
                                                                 # orders.guest_checkout(...) → status "paid"; assert_all_hold(conn)
def test_api_role_cannot_ddl_or_truncate(conn):                  # TRUNCATE orders / DROP TABLE orders → InsufficientPrivilege
def test_roles_sql_is_idempotent(database_url):                  # run roles.sql twice on an autocommit connection: no error
def test_roles_are_not_superusers(conn):                         # pg_roles.rolsuper false for both
# tests/data/test_schema.py: auth tables now exist in schema 'auth', not 'public'
# tests/scripts/test_check_shop_schema.py: missing auth.jwks is reported
# tests/scripts/test_reset_db.py: apply_schema runs roles.sql before db.sql
```

- [ ] **Step 2: Run** `uv run pytest tests/data tests/scripts -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - `roles.sql`: a `DO $$ … IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = …) THEN CREATE ROLE … END IF; … $$` block per role, then the `ALTER ROLE … SET search_path`.
  - `db.sql`: `DROP SCHEMA IF EXISTS auth CASCADE; CREATE SCHEMA auth;`. Create Task 1's tables in `auth` with `SET LOCAL search_path = auth` around the generated DDL, leaving the DDL itself untouched, then `RESET`. The grants go at the end.
  - `check_shop_schema`: check `(schema, name, kind)`, the five auth tables in `auth`.
  - `conftest`: apply `roles.sql` before `db.sql`.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check .` and `cd frontend && npm run typecheck`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(schema): separate database roles for the API and Better Auth`.

---

### Task 3: Seed — end date, realistic history, addresses

**Files:**
- Modify: `scripts/seed.py`, `scripts/reset_db.py`, `tests/conftest.py`
- Test: `tests/scripts/test_seed.py`, `tests/scripts/test_reset_db.py`

**Interfaces:**
- Produces: `timeline(end_date: date) -> Timeline`, a NamedTuple of `start, end, catalogue_date, opening_stock_date, reprice_date` (all aware UTC datetimes; `end` = `end_date` 23:59 London; `start` = London midnight on the same day of the month ten months earlier). `default_end_date(now: datetime | None = None) -> date` (yesterday in London). `generate(seed: int, end_date: date) -> tuple[list[dict], list[dict], dict]`; `data` gains `"order_addresses"`. `reset_db.main(["--end-date", "2026-11-23"])`. `conftest.SEED_END_DATE = date(2026, 11, 23)`, used by the `seeded` fixture.
- Removes: the module constants `START`, `END`, `REPRICE_DATE`, `N_CUSTOMERS`, `N_ORDERS`. Update every reference (`grep -rn "seed\.\(START\|END\|REPRICE_DATE\|N_\)" tests scripts`).

- [ ] **Step 1: Write failing tests** (pinned end date `date(2026, 11, 23)` throughout):

```python
def test_same_seed_and_end_date_generate_identical_data():
    assert seed.generate(42, END_DATE) == seed.generate(42, END_DATE)
def test_different_end_date_shifts_history():
    a, b = seed.generate(42, END_DATE)[2], seed.generate(42, END_DATE - timedelta(days=1))[2]
    assert max(o["created_at"] for o in a["orders"]) > max(o["created_at"] for o in b["orders"])
def test_history_spans_ten_months_ending_on_end_date():   # all orders within timeline(END_DATE).start..end
def test_default_end_date_is_yesterday_in_london():
    assert seed.default_end_date(datetime(2026, 11, 24, 0, 30, tzinfo=UTC)) == date(2026, 11, 23)
    assert seed.default_end_date(datetime(2026, 7, 1, 23, 30, tzinfo=UTC)) == date(2026, 7, 1)  # 00:30 BST on 2 July
def test_order_count_is_about_2500():                      # 2_200 <= len(orders) <= 2_800
def test_nights_are_quieter_than_evenings():               # London hours 01-06 count * 2 < hours 19-22 count
def test_later_months_sell_more_than_earlier_months():     # last 3 full months > first 3 by ≥ 15%
def test_customer_created_at_is_their_first_order():
def test_every_month_brings_new_customers():
def test_at_least_30_percent_of_customers_buy_once():
def test_every_order_has_a_delivery_address():             # len(order_addresses) == len(orders), country 'GB', valid postcode shape
def test_top_fifth_of_products_carry_over_40_percent_of_units():
def test_scenario_products_keep_their_stock():             # existing scenario asserts, re-run on the new seed
# keep: invariants parametrised test, reprice test (using timeline(END_DATE).reprice_date), refuse-outside-demo
def test_reset_db_passes_end_date(monkeypatch): ...         # reset_db.main(["--end-date","2026-11-23"]) calls seed.generate(42, date(2026,11,23))
```

- [ ] **Step 2: Run** `uv run pytest tests/scripts/test_seed.py tests/scripts/test_reset_db.py -q`. Expected: FAIL (`generate()` takes 1 positional argument).
- [ ] **Step 3: Implement `timeline`, `default_end_date`, and `generate(seed, end_date)`.** Put all the weights in one `PATTERNS` block at the top of the file. The simulation algorithm, which the tests do not fully determine:

```
for each London day d in [start, end]:
    expected = BASE_PER_DAY * GROWTH ** months_since_start(d) * WEEKDAY[d.weekday()] * SEASON.get(d.month, 1)
    n = poisson-like draw from rng (sum of Bernoulli trials, or Knuth's method; rng only, no numpy)
    times = n London times drawn by HOUR weights + uniform minute/second, converted to UTC
product weight = 1 / (rank ** 0.8) over a rng.shuffle of the sellable products (the scenario SKUs stay excluded)
customer per order: new with p = P_NEW (created_at = that order's time),
    else rng.choices(existing, weights = loyalty * exp(-days_since_last / 60))
    loyalty at creation: 0 with p = 0.45 (one-time buyers), else rng.paretovariate(1.5)
address per order: the customer's home city and postcode (fixed per customer), an invented street, phone "07700 900" + 3 digits
```

  Tune `BASE_PER_DAY` so seed 42 lands in 2,200–2,800 orders. Keep `pick_status`, payments, refunds, restocks and the scenario products as today, re-dated relative to `timeline(end_date)`. Write `order_addresses` in `write()` after `orders`. Give `reset_db` an `--end-date` option (ISO date, default `seed.default_end_date()`); `seed.main` gets the same.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: all PASS, including every invariant.
- [ ] **Step 5: Commit** `feat(seed): history ends yesterday, with realistic patterns and addresses`.

---

### Task 4: Catalogue expansion — brands, categories, price tiers, stock profiles

**Files:**
- Modify: `scripts/catalogue_data.py`, `scripts/catalogue_content.py`, `scripts/seed.py`, `AGENTS.md` (brand list only)
- Test: `tests/scripts/test_catalogue_data.py`, `tests/scripts/test_seed.py`

**Interfaces:**
- Consumes: Task 3's `generate(seed, end_date)`, `PATTERNS`, popularity weights.
- Produces: `CATEGORIES` with nine entries (`… cables, laptops, printers, networking`); `BRANDS: tuple[str, ...]` (14, the current eight first); about 110 `PRODUCTS`, all 55 current tuples unchanged; `CONTENT[sku]` for every SKU (price, unit_cost, tagline, description, specs); `LABELS` for the new categories (laptops: Screen, Processor, Memory, Storage, Battery, Weight; printers: Type, Print, Connection, Paper, Speed; networking: Type, Wi-Fi, Ports, Coverage, Speed). Also `COST_RATIO` additions per the spec, and `STOCK_PROFILE: dict[str, Literal["deep","standard","lean","slow"]]` covering every sellable SKU. In `seed.py`: `STOCK_PROFILES` in the `PATTERNS` block holds each profile's opening range, restock batch range and restock trigger. `RUN_OUT_SKUS` (3 or more) are not restocked in the final 21 days.

- [ ] **Step 1: Write the failing tests.**

```python
def test_nine_categories_in_nav_order():                  # [... "cables", "laptops", "printers", "networking"]
def test_fourteen_brands_current_eight_first():
def test_about_110_products_with_10_to_14_per_category():  # 100 <= len(PRODUCTS) <= 120
def test_existing_55_products_are_unchanged():            # pinned tuples for the 55 current SKUs (copy them into the test)
def test_every_brand_sells_at_least_three_products():
def test_each_category_spans_a_4x_price_range():          # max(price) >= 4 * min(price) per category
def test_prices_run_from_under_10_to_over_2000():
def test_every_product_has_specs_matching_its_category_labels():
def test_names_never_repeat_the_brand_and_slugs_follow_the_rule():  # existing rule, now over all products
def test_every_sellable_product_has_a_stock_profile():
# tests/scripts/test_seed.py (pinned END_DATE)
def test_end_stock_is_varied():   # available: >=3 at 0, >=5 in 1..5, >=5 over 150 (active, non-scenario products)
def test_scenario_products_keep_their_stock():            # unchanged from Task 3
def test_run_out_products_have_no_restock_in_last_21_days():
def test_order_count_is_about_2500():                     # still 2_200..2_800, retune if needed
```

- [ ] **Step 2: Run** `uv run pytest tests/scripts -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - Six new invented brands, each web-searched to make sure it isn't a real electronics or office brand. Record them in the report and in AGENTS.md's brand line.
  - New products follow the existing naming and copy rules (AGENTS.md tone: short, plain, confident).
  - Price tiers per category. Stock profiles assigned so the end-stock test holds.
  - New products have no manifest images yet; the storefront's image fallback covers them until Task 12.
  - The `featured` collection may swap one entry for a laptop.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check .` and `cd frontend && npm test`. Expected: PASS. Any frontend test that pins six categories is updated to nine.
- [ ] **Step 5: Commit** `feat(catalogue): 14 brands, laptops, printers and networking, price tiers and stock profiles`.

---

### Task 5: Analytics — windows, loading and metrics

**Files:**
- Modify: `pyproject.toml` (`uv add pandas numpy`)
- Create: `commercelab/analytics/__init__.py`, `windows.py`, `load.py`, `metrics.py`
- Test: `tests/analytics/test_windows.py`, `tests/analytics/test_metrics.py`, `tests/analytics/builders.py`

**Interfaces:**
- Produces, in `windows.py`: `Range = Literal["today", "7d", "30d", "90d", "ytd"]`; `class Window(NamedTuple): start: datetime; end: datetime`; `windows_for(range_: Range, now: datetime) -> tuple[Window, Window]` (current, previous). The current window starts at London midnight of today (`today`), of today − (N−1) days (`Nd`), or of 1 Jan (`ytd`), and ends at `now`. The previous window is the current one shifted back 1, 7, 30 or 90 London days (`ytd`: by `end − start`), keeping its local wall-clock times.
- Produces, in `load.py` (every money column int pence): `load_lines(conn, start, end) -> DataFrame[order_id, created_at, status, product_id, category, quantity, line_pence, cost_pence, order_total_pence]`; `load_payments(conn, start, end) -> DataFrame[order_id, status, amount_pence, created_at]`; `load_refunds(conn, start, end) -> DataFrame[order_id, amount_pence, created_at]`; `load_open_state(conn) -> OpenState(awaiting: DataFrame[order_id], unknown: DataFrame[order_id, amount_pence])`; `load_stock(conn, since) -> DataFrame[product_id, name, slug, category, available, sold_28d]` (active products; `sold_28d` from `stock_movements` `reason='sale'`); `load_latest(conn, limit) -> DataFrame[order_id, created_at, status, total_pence, city, lines]` (`lines`: list of `(name, quantity)` in product-name order); `load_categories(conn) -> DataFrame[slug, title]` in `position` order.
- Produces, in `metrics.py` (pure; `category: str | None`):
  - `headline(cur_lines, prev_lines, category) -> Headline` (`revenue`, `revenue_ex_vat`, `orders`, `average_order`, `margin_percent`, each current, previous and change)
  - `daily_series(lines, window, category) -> list[SeriesPoint]` and `hourly_series(lines, window, category)`
  - `category_mix(lines, categories, category) -> list[CategoryShare]`
  - `stock_watch(stock, category, limit=6) -> list[StockRow]`
  - `payments_card(payments, refunds, lines, open_state, category) -> PaymentsCard`
  - `latest_orders(latest, lines_for_filter, category, limit=8) -> list[LatestOrder]`
  - The result types are frozen dataclasses with `Decimal` money; field names match the API models in Task 7.

- [ ] **Step 1: Write the failing window tests.**

```python
NOW = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)  # 15:00 GMT
def test_today_compares_with_yesterday_at_the_same_time():
    cur, prev = windows_for("today", NOW)
    assert cur == Window(datetime(2026,11,24,0,0,tzinfo=UTC), NOW)
    assert prev == Window(datetime(2026,11,23,0,0,tzinfo=UTC), datetime(2026,11,23,15,0,tzinfo=UTC))
def test_30d_starts_29_london_days_ago(): ...                 # cur.start == 2026-10-26 00:00 GMT
def test_window_across_the_clock_change_uses_london_midnight(): # now 2026-10-27 12:00Z, "7d" start == 2026-10-20 23:00Z (BST midnight)
def test_ytd_starts_on_1_january_london(): ...
```

- [ ] **Step 2: Write the failing metric tests**, using `tests/analytics/builders.py`: `lines_df(rows)` and friends build DataFrames from short tuples, so the metric tests need no database. Exact values:

```python
def test_revenue_counts_only_paid_and_fulfilled_lines():         # pending/cancelled lines ignored
def test_category_filter_counts_matching_lines_and_their_orders():
    # order 1: monitor 449.00 + cable 9.00 (paid); order 2: cable 18.00 (fulfilled)
    h = headline(cur, empty, "monitors")
    assert h.revenue.current == Decimal("449.00") and h.orders.current == 1
def test_revenue_ex_vat_uses_vat_included():                    # 119.00 → 99.17
def test_margin_is_on_ex_vat_revenue():                         # 119.00 gross, cost 68.00 → (99.17-68.00)/99.17 = 31.4
def test_change_percent_is_none_when_previous_is_zero():
def test_change_percent_rounds_half_up_to_one_place():          # 110 vs 100 → 10.0 ; 1001 vs 1000 → 0.1
def test_empty_window_has_zero_figures_and_no_percentages():    # revenue 0.00, orders 0, average 0.00, margin None
def test_category_revenues_sum_to_all():                        # sum over each slug == headline(None)
def test_daily_series_has_a_point_per_london_day_including_zero_days():
def test_rolling_mean_needs_seven_days_and_uses_the_days_before_the_window():
def test_hourly_series_for_today_runs_to_the_current_hour():
def test_category_mix_lists_every_category_in_position_order_and_marks_selected():
def test_stock_watch_orders_sold_out_then_low_then_short_cover_max_six():
    # cover = available / (sold_28d / 28), floor; None when sold_28d == 0; short cover means < 14
def test_failure_rate_is_failed_over_all_attempts():            # 1 failed of 8 → 12.5
def test_refunds_are_allocated_to_category_lines_by_share():    # 30.00 refund on a 300.00 order whose monitor line is 200.00 → 20.00
def test_unknown_and_awaiting_are_filtered_by_category():
def test_latest_orders_include_every_status_and_no_personal_data():
    assert not {"name", "email", "phone"} & set(asdict(latest[0]))
```

- [ ] **Step 3: Run** `uv run pytest tests/analytics -q`. Expected: FAIL (module not found).
- [ ] **Step 4: Implement `windows.py`, then `metrics.py`, then `load.py`.** Pence come from SQL: `(quantity * unit_price * 100)::bigint`. Convert back with `Decimal(int(p)) / 100` quantised to `PENNY`. Do percentages in `Decimal`, `ROUND_HALF_UP`, one place. Rolling mean: pandas `rolling(7, min_periods=7).mean()` over integer pence, then round half up to a penny. Day bucketing: `created_at.dt.tz_convert("Europe/London").dt.date`. Add a loader smoke test, `test_loaders_return_pence_columns(conn, seeded)`, in `tests/analytics/test_load.py`.
- [ ] **Step 5: Run** `uv run pytest -q && uv run ruff check .`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(analytics): dashboard metrics in pandas`.

---

### Task 6: Admin token verification

**Files:**
- Modify: `pyproject.toml` (`uv add "pyjwt[crypto]"`), `commercelab/config.py`, `.env.example`
- Create: `commercelab/api/admin_auth.py`
- Test: `tests/api/test_admin_auth.py`

**Interfaces:**
- Produces: settings `auth_jwks_url: str = "http://127.0.0.1:3000/api/auth/jwks"`, `auth_issuer: str = "http://127.0.0.1:3000"`, `auth_audience: str = "http://127.0.0.1:3000"`.
- `class AdminPrincipal(NamedTuple): user_id: str; expires_at: datetime`
- `class InvalidAdminToken(Exception)`
- `class TokenVerifier: __init__(self, *, issuer: str, audience: str, fetch_jwks: Callable[[], dict], min_refetch_seconds: float = 30.0)`, `verify(self, token: str) -> AdminPrincipal`
- `get_verifier() -> TokenVerifier` (a process singleton built from settings; tests override it)
- `require_admin(authorization: Annotated[str | None, Header()] = None, verifier = Depends(get_verifier)) -> AdminPrincipal`. On failure: `HTTPException(401, "Sign in required", headers={"WWW-Authenticate": "Bearer"})`.
- `Admin = Annotated[AdminPrincipal, Depends(require_admin)]`

- [ ] **Step 1: Write the failing tests.** The fixture makes an Ed25519 key with `cryptography`, a JWKS dict holding its public JWK (`kid="k1"`), and a `sign(claims, key=..., kid=..., alg="EdDSA")` helper.

```python
def test_valid_token_returns_principal():
def test_expired_token_is_rejected():
def test_wrong_issuer_or_audience_is_rejected():                # parametrised
def test_hs256_and_none_algorithms_are_rejected():             # alg pinned to EdDSA
def test_signature_from_another_key_is_rejected():
def test_unknown_kid_refetches_jwks_once():                     # second key "k2" appears only on the 2nd fetch → accepted; fetch count == 2
def test_unknown_kid_does_not_refetch_more_than_every_30s():    # two bad tokens back to back → fetch count == 2, not 3
def test_missing_or_malformed_header_is_401_with_www_authenticate():  # via a tiny FastAPI app using Admin
```

- [ ] **Step 2: Run** `uv run pytest tests/api/test_admin_auth.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** with `jwt.PyJWKSet.from_dict` and `jwt.decode(token, key, algorithms=["EdDSA"], issuer=..., audience=..., options={"require": ["exp", "iss", "aud", "sub"]})`. The default `fetch_jwks` does a GET of `settings.auth_jwks_url` with `urllib.request` and a 3 s timeout. A JWKS fetch failure → `InvalidAdminToken`, never a 500.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(api): verify Better Auth JWTs for admin routes`.

---

### Task 7: Admin API — contract, dashboard route, live stream (contract freeze)

**Files:**
- Modify: `commercelab/api/models.py`, `commercelab/main.py`, `openapi.json`, `frontend/lib/api-types.ts`
- Create: `commercelab/analytics/dashboard.py`, `commercelab/analytics/live.py`, `commercelab/api/routes/admin.py`
- Test: `tests/api/test_admin_routes.py`, `tests/analytics/test_live.py`, `tests/analytics/test_dashboard.py`, `tests/api/test_openapi_export.py`

**Interfaces:**
- Consumes: Tasks 5 and 6.
- Produces, in `models.py` (money `Decimal`, percents `Decimal | None`): `MoneyFigureOut{current, previous, change_percent}`, `CountFigureOut{current:int, previous:int, change_percent}`, `PercentFigureOut{current, previous, change_points}`, `HeadlineOut{revenue: MoneyFigureOut, revenue_ex_vat: Decimal, orders: CountFigureOut, average_order: MoneyFigureOut, margin_percent: PercentFigureOut}`, `SeriesPointOut{at: datetime, revenue: Decimal, rolling_mean: Decimal | None}`, `CategoryShareOut{slug, title, revenue, selected: bool}`, `StockRowOut{name, slug, available: int, status: Literal["sold_out","low","short_cover"], days_cover: int | None}`, `PaymentsCardOut{awaiting_fulfilment: int, failure_rate_percent, unknown_count: int, unknown_amount: Decimal, refund_percent}`, `LatestLineOut{name, quantity:int}`, `LatestOrderOut{reference, placed_at, status: Literal["pending","paid","fulfilled","cancelled"], amount, city: str | None, lines: list[LatestLineOut]}`, `DashboardOut{generated_at, data_version:int, category: str | None, range: Range, window_start, window_end, series_unit: Literal["hour","day"], headline, series, categories, stock, payments, latest_orders}`.
- `build_dashboard(conn, *, category: str | None, range_: Range, now: datetime) -> DashboardOut`; an unknown category → `UnknownCategory(Exception)`, mapped to 422 in `api/errors.py`.
- `class DashboardCache: get_or_build(key: tuple, build: Callable[[], DashboardOut]) -> DashboardOut`, an LRU of 64. Key = `(category, range_, hub.version, london_today)`.
- `class ActivityHub: version: int; bump() -> int; subscribe() -> AsyncContextManager[asyncio.Queue[int]]; async run(url: str) -> None`. `run` does LISTEN with backoff from 1 s to 30 s, calls `bump()` after every (re)connect and on each notify, and runs until cancelled.
- Routes: `GET /admin/dashboard?category=&range=30d -> DashboardOut` (sync `def`, `Admin`, `Conn`); `GET /admin/events` (async, `Admin`). The stream is `StreamingResponse`, `text/event-stream`: first `event: activity\ndata: <version>\n\n`, then one per bump, `: ping\n\n` every 15 s, and it closes when `principal.expires_at` passes. `app.state.activity` holds the hub; `lifespan` starts `hub.run(settings.database_url)` as a task and cancels it at shutdown.

- [ ] **Step 1: Write the failing tests.**

```python
# tests/api/test_admin_routes.py  (override get_verifier with a stub accepting "good")
def test_dashboard_requires_a_token(client):                    # no header → 401
def test_dashboard_returns_snapshot_for_seed(client, seeded):   # 200, range "30d", categories length 9, latest_orders ≤ 8
def test_unknown_category_or_range_is_422(client, seeded):
def test_no_personal_data_in_dashboard(client, seeded):         # response text contains no seeded customer email or name
def test_public_routes_never_expose_admin_fields():             # openapi: no non-/admin schema reachable from public paths has unit_cost/margin/cost
def test_events_requires_a_token(client):
def test_events_stream_sends_current_version_first():           # stub hub version 7 → first chunk "event: activity\ndata: 7"
# tests/analytics/test_dashboard.py
def test_cache_builds_once_per_version():                       # two calls same key → build called once; bump → twice
def test_dashboard_today_on_fresh_seed_is_empty_but_valid(conn, seeded):  # now = SEED_END_DATE + 1 day 09:00 → orders.current == 0, series hourly
# tests/analytics/test_live.py  (concurrency, committed_db)
async def test_hub_bumps_on_committed_change():
async def test_hub_fans_out_to_every_subscriber():
async def test_hub_reconnects_and_bumps_after_connection_loss():  # pg_terminate_backend(listener pid) → version increases within 5 s
```

  The existing `test_openapi_export` must fail until `export_openapi` runs. Confirm that it does.
- [ ] **Step 2: Run** `uv run pytest tests/api tests/analytics -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the models, `build_dashboard` (one connection; the loaders, then the metrics), the cache, the hub and the routes. Keep `main.py` thin: router include and lifespan only.
- [ ] **Step 4: Regenerate the contract:** `uv run python -m scripts.export_openapi && cd frontend && npm run gen:api`.
- [ ] **Step 5: Run** `uv run pytest -q && uv run ruff check . && (cd frontend && npm run typecheck)`. Expected: PASS.
- [ ] **Step 6: Mutation-check:** remove `Admin` from `/admin/dashboard`, confirm `test_dashboard_requires_a_token` fails, then restore it. Remove the per-version cache key, confirm `test_cache_builds_once_per_version` fails, then restore it.
- [ ] **Step 7: Commit** `feat(api): admin dashboard snapshot and live activity stream`.

---

### Task 8: Frontend shell — Better Auth routes, sign-in, admin guard, footer link

**Files:**
- Create: `frontend/app/api/auth/[...all]/route.ts`, `frontend/lib/auth-client.ts`, `frontend/app/admin/sign-in/page.tsx`, `frontend/components/admin/sign-in-form.tsx`, `frontend/components/shell/shop-only.tsx`, `frontend/lib/admin-api.ts`
- Modify: `frontend/app/layout.tsx`, `frontend/components/shell/shop-header-slot.tsx`, `frontend/components/shell/site-footer.tsx`
- Test: `frontend/components/shell/shop-only.test.ts` (vitest, pure helper `isAdminPath(pathname)`)

**Interfaces:**
- Consumes: `auth` (Task 1), `DashboardOut` types (Task 7).
- Produces: `isAdminPath(pathname: string | null): boolean`; `ShopOnly({ children })` renders nothing on admin paths. `ShopHeaderSlot` returns `null` on admin paths. In `admin-api.ts` (`server-only`): `requireSession(): Promise<Session>` redirects to `/admin/sign-in` when there's no session; `adminToken(): Promise<string>` uses `auth.api.getToken({ headers: await headers() })`; `adminGet<T>(path: string, query?: Query): Promise<T>` adds `Authorization: Bearer`, and a backend 401 → `redirect("/admin/sign-in")`; `adminStream(path, signal): Promise<Response>`.

- [ ] **Step 1: Write the failing vitest:** `isAdminPath("/admin")`, `("/admin/sign-in")` → true; `("/administrator")`, `("/")`, `(null)` → false. Run `npm test`. Expected: FAIL.
- [ ] **Step 2: Implement** `isAdminPath`, `ShopOnly` (wrap `SiteFooter` and `BagDrawer` in `layout.tsx`) and the admin branch in `ShopHeaderSlot`.
- [ ] **Step 3: Mount Better Auth** with `toNextJsHandler(auth)` in `app/api/auth/[...all]/route.ts`. Create `authClient` with `usernameClient()`.
- [ ] **Step 4: Build the sign-in page:** a centred card on `bg-surface`, heading "Staff sign-in", fields Username and Password, one pill button "Sign in". Error copy: "That username and password don't match." On success, `router.replace("/admin")`. If already signed in (server check), redirect to `/admin`.
- [ ] **Step 5: Add the footer link:** "Staff sign-in" → `/admin/sign-in`, `text-muted`, in the company-details row.
- [ ] **Step 6: Run** `npm test && npm run typecheck && npm run lint`. Expected: PASS.
- [ ] **Step 7: Commit** `feat(frontend): Better Auth sign-in and admin shell`.

---

### Task 9: create-admin script

**Files:**
- Create: `frontend/scripts/create-admin.ts`
- Modify: `frontend/package.json` (`"create-admin": "node scripts/create-admin.ts"`)
- Test: `frontend/e2e/admin.spec.ts` (sign-in part, Task 11) exercises it; add `frontend/scripts/create-admin.test.ts` for argument parsing.

**Interfaces:**
- Produces: `npm run create-admin -- --username <name> [--email <email>]`. The password comes from `ADMIN_PASSWORD` or a hidden prompt (asked twice and compared). It must be at least 12 characters. The email defaults to `<username>@staff.commercelab.invalid`. Exits 1 if the username exists. `parseArgs(argv: string[]): { username: string; email: string }` throws on a missing `--username` or a `--password` flag.

- [ ] **Step 1: Write the failing vitest** for `parseArgs`: the default email; rejects a missing username; rejects `--password` with the message "Pass the password through the prompt or ADMIN_PASSWORD, never as an argument."
- [ ] **Step 2: Implement.** `const ctx = await auth.$context;`, `ctx.password.hash(password)`, `ctx.internalAdapter.createUser({ name: username, email, username, displayUsername: username, emailVerified: true })`, `ctx.internalAdapter.linkAccount({ userId, providerId: "credential", accountId: userId, password: hash })`. Load `createAuth` from `../lib/auth-config.ts` with env from `process.env`. Verify by running it against `commercelab` and signing in on `npm run dev`.
- [ ] **Step 3: Run** `npm test && npm run lint`. Expected: PASS.
- [ ] **Step 4: Commit** `feat(frontend): create-admin script`.

---

### Task 10: Dashboard page — layout A, filters, live refresh

**Files:**
- Create: `frontend/app/admin/page.tsx`, `frontend/app/api/admin/dashboard/route.ts`, `frontend/app/api/admin/events/route.ts`, `frontend/lib/admin-params.ts`, `frontend/lib/admin-format.ts`, `frontend/components/admin/{admin-header,filter-bar,kpi-row,revenue-chart,live-orders,category-mix,stock-watch,payments-card,dashboard}.tsx`, `frontend/components/admin/use-live-dashboard.ts`
- Test: `frontend/lib/admin-params.test.ts`, `frontend/lib/admin-format.test.ts`, `frontend/components/admin/use-live-dashboard.test.ts`

**Interfaces:**
- Consumes: `adminGet`, `adminStream`, `requireSession` (Task 8); `components["schemas"]["DashboardOut"]` (Task 7); `formatGBP` (`lib/money.ts`).
- Produces: `parseAdminParams(search: Record<string, string | string[] | undefined>, categories: string[]): { category: string | null; range: Range }`. `formatChange(change: string | null, unit: "percent" | "points"): { text: string; tone: "up" | "down" | "flat" }`. `formatRelative(iso: string, now: Date): string` ("just now" under 60 s, "N min ago", "N h ago", then "24 Nov, 14:05"). `useLiveDashboard(initial: DashboardOut, query: string): { data: DashboardOut; status: "live" | "reconnecting"; updatedAt: Date }`.
- Relays: `GET /api/admin/dashboard?…` (no session → 401 JSON; otherwise forwards status and body unchanged; an unreachable backend → 502, as in `lib/proxy.ts`). `GET /api/admin/events` (no session → 401; otherwise returns the upstream body as `text/event-stream` with `cache-control: no-cache, no-transform` and `x-accel-buffering: no`, aborting upstream on `request.signal`).

- [ ] **Step 1: Write the failing vitests.**

```ts
parseAdminParams({ category: "Monitors", range: "week" }, slugs) → { category: null, range: "30d" }
parseAdminParams({ category: "monitors", range: "7d" }, slugs)   → { category: "monitors", range: "7d" }
formatChange(null, "percent")  → { text: "—", tone: "flat" }
formatChange("-4.9", "percent") → { text: "−4.9%", tone: "down" }   // U+2212
formatChange("0.3", "points")  → { text: "+0.3 pts", tone: "up" }
formatRelative(t - 30s) → "just now"; (t - 2 min) → "2 min ago"; (t - 3 h) → "3 h ago"
useLiveDashboard: on "activity" event → fetches /api/admin/dashboard?<query> once (two events within 1 s → one fetch);
                  on EventSource error → status "reconnecting"; on reopen → refetch;
                  fetch 401 → window.location.assign("/admin/sign-in")
```

  (Mock `EventSource` and `fetch`; use fake timers for the 1 s throttle.)
- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement** the helpers, the hook and the two relays.
- [ ] **Step 4: Build the page,** following the approved mockup (`.superpowers/brainstorm/21465-1795538145/content/dashboard-layout.html`, option A), with shop tokens:
  - `app/admin/page.tsx` (server) runs `requireSession()`, `parseAdminParams`, then `adminGet("/admin/dashboard", …)`, and renders `<Dashboard initial query>`.
  - Header: "CommerceLab Admin", a live dot with "Live · updated Ns ago" or "Reconnecting…", the username, "Sign out".
  - Filter bar: category pills (All plus the nine from `categories`) and a range menu (Today, Last 7 days, Last 30 days, Last 90 days, Year to date). Both are `<Link>`s that change the URL.
  - KPI row: Revenue (ex-VAT beneath), Orders, Average order (label "Average spend on <Title> per order" when filtered), Gross margin.
  - Then the chart (2/3) with Live orders (1/3), then Category mix, Stock to watch and Orders & payments.
  - The chart is plain SVG: daily bars or a line plus the rolling mean, and the hourly series for Today. Hover or focus shows the point's date and revenue strings.
  - The empty state copy is "No orders in this period."
  - Below 768 px, stack the panels and let the KPI row wrap two by two.
- [ ] **Step 5: Run** `npm test && npm run typecheck && npm run lint`, then check it by eye on `npm run dev` with a signed-in admin at 1440 and 390 px widths.
- [ ] **Step 6: Commit** `feat(frontend): live admin dashboard`.

---

### Task 11: End-to-end tests

**Files:**
- Create: `frontend/e2e/admin.spec.ts`
- Modify: `frontend/playwright.config.ts`, `frontend/e2e/support.ts`

**Interfaces:**
- Consumes: everything above. `support.ts` gains `createAdmin(username, password)` (runs `npm run create-admin` with `ADMIN_PASSWORD` and `DATABASE_URL` set to the e2e database) and `signIn(page, username, password)`.
- Config: the backend command runs `reset_db` with the owner URL, then starts uvicorn with `DATABASE_URL=postgresql://commercelab_api@localhost/<e2e db>`. The web env and `createAdmin` use `postgresql://commercelab_auth@localhost/<e2e db>`. `support.resetDatabase` keeps the owner URL.
- Config: the backend env adds `AUTH_JWKS_URL=http://127.0.0.1:${WEB_PORT}/api/auth/jwks` and `AUTH_ISSUER`/`AUTH_AUDIENCE=http://127.0.0.1:${WEB_PORT}`. The web env adds `DATABASE_URL`, `BETTER_AUTH_SECRET` (a fixed test value), `BETTER_AUTH_URL=http://127.0.0.1:${WEB_PORT}`. The backend-down server gets the same auth env.

- [ ] **Step 1: Write the tests** (each `beforeAll`: `resetDatabase()` then `createAdmin`):

```ts
test("signed-out /admin redirects to sign-in")
test("wrong password shows the mismatch message")
test("sign in shows the dashboard with nine categories and a revenue figure")
test("an order placed in the shop appears on the dashboard within 5 seconds")   // two pages: admin open, shop checkout via existing helpers; expect feed row with the product name and revenue text to change
test("category filter changes the figures and the URL")
test("expired session redirects to sign-in")    // clear cookies, wait for next event/refetch (place an order) → URL /admin/sign-in
test("backend admin route without a token is 401")   // request.get(apiUrl("/admin/dashboard"))
```

- [ ] **Step 2: Run** `cd frontend && npm run e2e`. Expected: the admin specs PASS and the existing specs still PASS.
- [ ] **Step 3: Commit** `test(e2e): admin dashboard`.

---

### Task 12: Generated product photos into the seed

Runs only after the owner approves the contact sheet (`docs/reviews/2026-11-24-product-photos.html`). The controller produces the photos with Codex beforehand. This task receives `assets/product-photos/*.webp` and `assets/product-photos/photos.json` (`[{slug, position, file, alt}]`).

**Files:**
- Modify: `scripts/image_manifest.py`, `scripts/image_manifest.json`, `scripts/reset_db.py`, `scripts/compose_smoke.sh`, `frontend/playwright.config.ts`, `.gitignore` (if needed), `Dockerfile` (if it copies `.cache`)
- Delete: `scripts/fetch_images.py`, `tests/scripts/test_fetch_images.py` (if present)
- Test: `tests/scripts/test_image_manifest.py`, `tests/scripts/test_reset_db.py`

**Interfaces:**
- Produces: `ManifestImage(position, sha256, content_type, path, licence, credit, alt)`, where `path` is relative to the repo root and replaces `download_url`/`source_url`. `ASSETS_DIR = Path("assets/product-photos")`. `cached_bytes(sha256)` keeps its name and signature, reads the file named for that hash, and raises `FileNotFoundError` naming the file if it is missing or its hash differs.

- [ ] **Step 1: Write the failing tests.**

```python
def test_every_product_has_at_least_one_photo():          # every active SKU's slug in the manifest
def test_spotlight_and_featured_have_three_photos():
def test_manifest_hashes_match_the_files():               # sha256(file bytes) == entry.sha256 for every entry
def test_every_photo_is_webp_at_most_1600_wide():         # RIFF/WEBP header; width parsed from the VP8/VP8L/VP8X chunk
def test_provenance_is_recorded():                        # licence "Generated for CommerceLab", credit "OpenAI image model via Codex"
def test_reset_db_needs_no_download():                    # reset_db no longer imports fetch_images; a missing asset exits naming the file
```

- [ ] **Step 2: Run** `uv run pytest tests/scripts -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Build `image_manifest.json` from `photos.json` and the file hashes. Remove `fetch_images` and every use of `FETCH_IMAGES` / `.cache/images` (Playwright's backend command, `compose_smoke.sh`, docs commands).
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check .`, then reset a scratch `commercelab_photos_e2e` database with `reset_db` and confirm `SELECT count(*) FROM images` equals the number of manifest entries. Drop the scratch database afterwards. Expected: PASS.
- [ ] **Step 5: Commit** `feat(images): generated product photos replace stock photos`.

---

### Task 13: Compose, one-off reseed script, docs

**Files:**
- Create: `scripts/reseed_docker.sh`
- Modify: `compose.yaml`, `.env.example`, `docs/architecture.md`, `AGENTS.md`, `README.md`
- Test: `tests/scripts/test_reseed_docker.py` (runs the script with `--dry-run` and asserts it refuses without a confirmation; uses `bash -n` for syntax)

**Interfaces:**
- `compose.yaml`: `api` gets `DATABASE_URL: postgresql://commercelab_api@db:5432/commercelab` with `PGPASSWORD: ${COMMERCE_API_DB_PASSWORD:?…}`. `web` gets `DATABASE_URL: postgresql://commercelab_auth:${COMMERCE_AUTH_DB_PASSWORD:?…}@db:5432/commercelab`, `BETTER_AUTH_SECRET: ${BETTER_AUTH_SECRET:?Set BETTER_AUTH_SECRET in .env}`, `BETTER_AUTH_URL: http://127.0.0.1:${WEB_HOST_PORT:-3000}`. `api` gets `AUTH_JWKS_URL: http://web:3000/api/auth/jwks` and `AUTH_ISSUER`/`AUTH_AUDIENCE: http://127.0.0.1:${WEB_HOST_PORT:-3000}`.
- `scripts/reseed_docker.sh [--dry-run] --admin <username>`: `set -euo pipefail`.
  1. Refuse unless run from the repo root, `docker compose ps db` is running, and the user types `replace` at the prompt.
  1a. In the Compose `db`: apply `roles.sql`, then `ALTER ROLE commercelab_api PASSWORD :'p'` and the same for `commercelab_auth`, via `psql -v` from `COMMERCE_API_DB_PASSWORD` and `COMMERCE_AUTH_DB_PASSWORD` (both required; refuse if unset). The values never go on argv.
  2. `uv run python -m scripts.reset_db` (native `commercelab`).
  3. `npm --prefix frontend run create-admin -- --username "$ADMIN"` against native `commercelab`. The admin then travels in the dump. No `jwks` exist yet, so the Compose web service creates its own keys with its own secret.
  4. `pg_dump -Fc` to `"${TMPDIR:-/tmp}/commercelab-reseed-$(date +%s).dump"`.
  5. `docker compose stop web api`.
  6. `docker compose exec -T db psql -U commercelab -d commercelab -v ON_ERROR_STOP=1 -c 'DROP SCHEMA IF EXISTS auth CASCADE; DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION commercelab;'`.
  7. `docker compose exec -T db pg_restore -U commercelab -d commercelab --single-transaction --exit-on-error --no-owner --role=commercelab < dump`.
  8. Compare `count(*)` of orders, order_items, products, customers and auth."user" between native and Compose; check `has_table_privilege('commercelab_auth', 'orders', 'SELECT')` is false and `has_table_privilege('commercelab_api', 'orders', 'SELECT')` is true in Compose; exit 1 on any mismatch.
  9. `docker compose up -d api web`. Print the dump path.

  `--dry-run` prints the steps and touches nothing.

- [ ] **Step 1: Write the failing script test**, then run `uv run pytest tests/scripts/test_reseed_docker.py -q`. Expected: FAIL.
- [ ] **Step 2: Implement the script and the Compose env.** Run `docker compose config`; expected: valid.
- [ ] **Step 3: Update the docs:**
  - `architecture.md`: §2 adds auth tables and triggers; §7 changes "no database access" to "only Better Auth's tables"; a new §13 "Admin and analytics" covers the flow diagram, metric definitions (link to the spec), live updates and the JWT check; §8 adds the scripts; §11 removes Analytics (first part) and Authentication (admin only).
  - `AGENTS.md`: the determinism rule becomes "fixed for a given `(seed, end date)`"; add commands (`create-admin`, `reseed_docker.sh`) and paths (`commercelab/analytics/`).
  - `README.md`: admin sign-in and reseed.
- [ ] **Step 4: Run the full gate:** `uv run pytest -q && uv run ruff check . && (cd frontend && npm test && npm run typecheck && npm run lint && npm run e2e)`. Expected: all PASS.
- [ ] **Step 5: Run the reseed (owner present):** `bash scripts/reseed_docker.sh --admin <owner's username>`. Sign in at `http://127.0.0.1:3000/admin/sign-in`, then place one order in the shop and watch it arrive.
- [ ] **Step 6: Commit** `feat: Compose auth settings, one-off reseed script, docs`.
