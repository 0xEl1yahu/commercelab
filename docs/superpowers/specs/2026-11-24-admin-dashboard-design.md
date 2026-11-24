# Admin dashboard

24 November 2026 · Draft for owner approval · Branch `admin/dashboard`

Decisions are marked **Owner** (decided by the owner in the brainstorm) or
**Builder** (proposed by the builder; the owner can overturn any of them).

## Intent

The shop needs a back office that feels as real as the storefront. The owner
signs in and watches the shop trade: sales, orders, payments, stock and
customers, updating within seconds of a checkout, and narrowed to one category
when they want. It is a window, not a control panel: nothing on it changes data.

It is also the first piece of the analytics phase in AGENTS.md: Python (pandas
and NumPy) computes every figure, TypeScript only draws it.

## Goals

1. A sign-in page and a private dashboard at `/admin`, reached from a link in the storefront.
2. One page, layout A (below): headline figures, a revenue chart beside a live order feed, then category mix, stock to watch, and orders and payments.
3. Every panel can be filtered by category and by date range.
4. The page updates by itself within about a second of a checkout, payment or refund being committed.
5. Demo data that looks like a real shop's history, ending yesterday. New activity comes only from real checkouts in the storefront.
6. A bigger catalogue (about 110 products, 14 brands, 9 categories, wide price tiers, varied stock), with one consistent set of generated product photos.

## Non-goals (this delivery)

- Any action: fulfilling, cancelling, refunding, restocking, editing products. **Owner**: read-only for now.
- Separate pages (layout B's Sales / Orders / Stock / Customers). The page should be built so it can split later.
- Deeper analysis beyond what layout A shows: basket affinity, customer segments (RFM), Pareto/ABC, anomaly alerts, forecasting. Listed in the brainstorm as possible next steps.
- Roles and permissions. Every admin account sees everything.
- Customer names, emails or phone numbers on the dashboard. It does not need them. **Builder**.
- Public sign-up, password reset by email, two-factor sign-in.

## Anti-goals (a failure even if it works)

- Any admin figure, `unit_cost` or margin reaching the public API or an unauthenticated request.
- A figure computed in the browser. The frontend formats strings the API returns; it does no arithmetic on money.
- A dashboard showing activity the shop could not have produced. The seed's history must satisfy the same invariants checkout does (`assert_all_hold`).
- A second source of truth: a separate auth database, a metrics store, or a cache that outlives a data change.

## Approaches considered

**Live updates.** (a) PostgreSQL `NOTIFY` on commit, pushed to the page as
server-sent events (SSE), after which the page refetches figures; (b) the page
polls every few seconds. **Owner chose (a)**: instant, and idle when the shop is
quiet. Polling makes every open tab trigger a pandas recompute every few seconds
whether or not anything changed.

**How FastAPI trusts the sign-in.** (a) Better Auth's JWT plugin issues a
short-lived signed token, and FastAPI verifies it against Better Auth's public
keys (JWKS); (b) FastAPI reads Better Auth's session table directly; (c) a
shared secret between Next.js and FastAPI. **Owner chose (a)**. (b) ties Python
to Better Auth's internal storage and cookie format; (c) can't tell who is
asking, and one leaked secret is full access.

**Layout.** (A) one page, everything at a glance; (B) sidebar with separate
pages; (C) live feed first. **Owner chose A.** Mockup:
`.superpowers/brainstorm/21465-1795538145/content/dashboard-layout.html`.

**New activity.** (a) a simulator that places orders through the real checkout;
(b) seeded history plus real orders only. **Owner chose (b)**, with a richer seed
that ends yesterday. The builder check showed a simulator would need a
realistic pace, restocking and protection for the scenario products to avoid
distorting the figures; the owner decided it isn't needed. Consequence, accepted:
after the one-off Docker reseed, recent windows empty out day by day unless
orders are placed in the shop or the database is reseeded.

## Shape of the system

```
browser ──/admin pages, /api/auth/*, /api/admin/*──▶ Next.js server ──Bearer JWT──▶ FastAPI /admin/* ──▶ PostgreSQL
                                                        │                                   ▲  LISTEN shop_activity
                                                        └── Better Auth (user/session tables) ┘
```

The browser still talks only to Next.js, and `API_URL` stays server-only.

### Authentication (Better Auth)

- **Owner**: Better Auth, username and password. Uses the `username` and `jwt` plugins.
- **Owner**: Better Auth's tables (`user`, `session`, `account`, `verification`, `jwks`) live in the same PostgreSQL, in schema `auth`, and are defined in `commercelab/data/db.sql` like every other table, so a reset rebuilds them. **Builder**: generate the DDL with the Better Auth CLI, then commit it into `db.sql`, not via Better Auth's own migrator.
- **This changes a stated rule.** `docs/architecture.md` §7 says the frontend has "no database access". The Next.js server now connects to PostgreSQL, **for the auth tables only**, and the database enforces that (next section). Shop data is still read only through FastAPI. The architecture doc must say so.

### Database roles

**Owner** (from a review of the plan): if the Next.js process were compromised, it must not get the shop. If FastAPI were compromised, it must not get password hashes or signing keys. So each process connects as its own role, and the database enforces the boundary:

| Role | Used by | Can |
|---|---|---|
| owner (Docker `commercelab`, natively your local superuser) | `db.sql`, seed, `reset_db`, reconcile, tests | everything; owns all objects |
| `commercelab_api` | FastAPI | `SELECT, INSERT, UPDATE, DELETE` on every table in `public`, `SELECT` on `product_availability`, `USAGE, SELECT` on `public` sequences, `LISTEN`. **No `USAGE` on schema `auth`.** No DDL, no `TRUNCATE` |
| `commercelab_auth` | Next.js (Better Auth), `create-admin` | `USAGE` on schema `auth`; `SELECT, INSERT, UPDATE, DELETE` on its five tables. **No privileges on any `public` table.** Default `search_path = auth` |

- **Owner**: Better Auth's tables live in their own schema, `auth` (`auth."user"`, `auth.session`, `auth.account`, `auth.verification`, `auth.jwks`). The boundary shows in the layout, and grants are per schema.
- **Builder**: roles are cluster-wide objects in PostgreSQL, so they are created by an idempotent `commercelab/data/roles.sql` (a `DO` block: create the role if missing, `LOGIN`, `NOSUPERUSER`, no password). It runs before `db.sql` wherever `db.sql` runs: `reset_db`, the test fixture and the reseed script. `db.sql` creates schema `auth` and holds every `GRANT`, so a reset rebuilds them.
- **Builder**: passwords never live in SQL. Natively, local PostgreSQL uses `trust`, so the roles log in without one. In Docker, the reseed script sets them with `ALTER ROLE … PASSWORD` from `COMMERCE_API_DB_PASSWORD` and `COMMERCE_AUTH_DB_PASSWORD`.
- **Builder**: e2e runs as the real roles. The backend connects as `commercelab_api` and Next.js as `commercelab_auth`, while `reset_db` keeps running as the owner. A missing grant then fails e2e rather than production.
- **Builder**: sign-up is disabled. Accounts come from a script (`frontend/scripts/create-admin.ts`) that calls Better Auth's own server API, so password hashing stays Better Auth's. It takes the username and reads the password from a prompt, never from argv.
- **Builder**: the entry point is a quiet "Staff sign-in" link in the storefront footer, going to `/admin/sign-in`. `/admin` without a session redirects there; a signed-in admin has a "Sign out" control.
- **Owner**: FastAPI verifies the JWT. The Next.js server gets a token for the current session server-side only (`auth.api.getToken`); the HTTP endpoints `/api/auth/token` and `/api/auth/is-username-available`, the unused `/api/auth/sign-in/email`, and the jwt plugin's `set-auth-jwt` header are disabled so browser code can never obtain a token or enumerate usernames (amended 24 Nov after the Task 8 review), sends it as `Authorization: Bearer`, and FastAPI checks it with PyJWT against the JWKS:
  - pin the algorithm (EdDSA, Better Auth's default), and check signature, `exp`, `iss` and `aud`;
  - JWKS URL from a setting (`AUTH_JWKS_URL`, natively `http://127.0.0.1:3000/api/auth/jwks`, in Compose `http://web:3000/api/auth/jwks`), fetched lazily and cached, refetched on an unknown `kid`;
  - missing, invalid or expired token → `401`; no admin route ever answers without one.
- **Builder**: token lifetime 15 minutes. The Next.js server fetches a fresh one when needed; the browser never holds it.

### Admin API (FastAPI)

New router `commercelab/api/routes/admin.py`, every route behind a `require_admin` dependency. Models in `api/models.py`, then `export_openapi`, as for every contract change. Money is a string, as everywhere else.

| Route | Returns |
|---|---|
| `GET /admin/dashboard?category=&range=` | Everything layout A shows, in one response: headline figures with previous-period comparison, chart series, category mix, stock to watch, orders and payments card, and the latest orders for the feed |
| `GET /admin/events` | SSE stream: an `activity` event (no payload beyond a sequence number) each time the shop's data changes, plus a heartbeat comment every 15 s |

**Builder**: one dashboard endpoint, not one per panel. The page refetches once per change and every panel agrees on the same snapshot. If the page splits into layout B later, the endpoint can split with it.

`category` is a category slug or absent (all). `range` is one of `today`, `7d`, `30d` (default), `90d`, `ytd`. Unknown values → `422`.

### Where the figures are computed

New module `commercelab/analytics/` (pandas and NumPy as new dependencies):

- SQL loads the rows a request needs (order lines joined to orders and products for the window and the previous window; payments; refunds; current availability) into DataFrames.
- pandas and NumPy compute every figure. Money stays exact: amounts are loaded as integer pence (or `Decimal`), never floats, and converted back to `Decimal` strings at the edge. **Builder**.
- The VAT rule comes from `commercelab/domain/pricing.py`, not a second copy.
- Results are cached in-process, keyed by `(category, range, data_version, time bucket)`, where the time bucket is `now` floored to 5 minutes (only in the key: the snapshot is built with the real `now` of the first request in the bucket). `data_version` increases on every `NOTIFY`, so ten open tabs cost one computation per change and nothing stale survives a change. The time bucket keeps "vs previous period" comparisons and today's hourly series current in a quiet shop: a cached figure is never behind the data; comparisons may be up to 5 minutes behind the clock. **Builder** (amended 24 Nov after the Task 7 review: a date-only key froze comparisons at the day's first build).

### Live updates

- **Builder**: statement-level triggers on `orders`, `payments`, `refunds` and `inventory` call `pg_notify('shop_activity', '')`. Triggers cover every writer (checkout, reconcile, seed) without each remembering to. PostgreSQL delivers a notification only when the transaction commits and folds duplicates within one transaction, so a rolled-back checkout sends nothing and a seed sends one.
- FastAPI holds **one** dedicated `LISTEN` connection per process (not from the pool), bumps `data_version`, and fans each change out to every open SSE stream.
- Next.js route `GET /api/admin/events` checks the session, attaches the JWT and relays the stream unchanged. When the token expires, FastAPI closes the stream and the browser's `EventSource` reconnects, getting a fresh token.
- **Builder**: the page refetches `/api/admin/dashboard` on each `activity` event, at most once a second, and once on reconnect, since events may have been missed while disconnected. The "Live · updated Ns ago" label reflects the last successful refetch; when the stream is down it says "Reconnecting…".

## Metric definitions

All in Python. Day boundaries are **Europe/London**; timestamps stay UTC in the database. **Builder**.

- **Counted orders**: status `paid` or `fulfilled`, placed (`created_at`) in the window.
- **Category filter**: a line counts if its product is in the category; an order counts if it has at least one such line. **Builder**, as agreed in the brainstorm.
- **Revenue**: Σ `quantity × unit_price` of counted lines (VAT-inclusive, snapshot prices). Shown with an ex-VAT line beneath it.
- **Orders**: distinct counted orders.
- **Average order**: revenue ÷ orders. Under a category filter it reads "average spend on <category> per order".
- **Gross margin %**: (revenue ex VAT − Σ `quantity × unit_cost`) ÷ revenue ex VAT. **Builder**: margin is measured against ex-VAT revenue, since VAT is not the shop's money. **Owner**: product costs stay as they are (`COST_RATIO` in `scripts/catalogue_content.py`, a share of the VAT-inclusive price), so overall margin is about 19% after the catalogue expansion (laptops, at 0.80 of the VAT-inclusive price, make about 4% and are over 40% of revenue; monitors about 14%). **Owner** (24 Nov): left as is. The mockup's figures came from the older Docker database and are not a reference.
- **Comparison**: the same figure over the preceding window of equal length, shown as % change (points for margin).
- **Chart**: revenue per day with a 7-day rolling mean (pandas `rolling`). For `today`, revenue per hour, no rolling mean.
- **Category mix**: revenue per category in the window; with a filter, the selected one is highlighted and the others stay visible.
- **Stock to watch**: sold out (available 0, active products), low (available ≤ 5), or under 14 days of cover, where cover = available ÷ mean daily units sold over the last 28 days. At most 6 rows, worst first. Uses the `product_availability` view.
- **Orders and payments**: paid and awaiting fulfilment (current count); payment failure rate (failed ÷ all attempts in the window); unknown payments to reconcile (current count and amount); refunds as % of revenue in the window. Refunds under a category filter are allocated to lines by their share of the order total.
- **Live orders**: the 8 most recent orders of any status (filtered by category if set), with line summaries ("Desk Mat ×2, USB-C Cable"), status, amount, delivery city and relative time. No names or emails.

## Demo data

**Owner**: the schema and data can change, and the Docker database is reseeded once.

### Seed (`scripts/seed.py`)

- **End date**: `--end-date`, default yesterday (London), at 23:59. Start is ten months earlier. Same `(seed, end date)` gives identical rows; tests pin an end date. This replaces "fixed dates" with "fixed for a given end date". AGENTS.md and the architecture doc need updating to match.
- **Realistic patterns** (**Builder**, weights in one table at the top of the file):
  - hour of day (quiet 01:00–06:00, peaks at lunch and 19:00–22:00) and day of week (heavier at weekends);
  - steady growth (about 3% a month) with a November–December lift;
  - product popularity skewed, so a few products carry most units;
  - customers acquired every month; each customer's `created_at` is their first order; repeat buying follows a decaying probability, so many buy once and a loyal minority buy often;
  - a delivery address on every order, from a list of UK cities and invented streets;
  - order count around 2,500 over the ten months (**Builder**).
- **Kept**: the existing scenarios (limited, low-stock, sold-out and discontinued products, mid-period repricing, pending, unknown and refunded orders), re-dated relative to the end date. The storefront's e2e tests depend on them.

### Catalogue expansion

**Owner** (24 Nov 2026): a shop this size has more brands, wider price ranges and more varied stock than the current 55 products.

- **Size**: about 110 products (about 12 per category) across **14 brands**: the current eight (Halden, Marlow, Tessel, Kestrel, Aster, Orrin, Corda, Lumi) plus six new invented ones. **Builder**: each new name is checked by web search not to be a real electronics or office brand. The full list goes in AGENTS.md.
- **Categories**: the current six plus **laptops**, **printers** (including scanners and ink) and **networking** (routers, mesh, switches, access points), in that order after cables.
- **Price ranges**: each category has budget, mid and premium tiers. Across the shop, prices run from about £6 (a cable) to about £2,499 (a premium laptop). Within each category, the dearest product is at least 4 times the cheapest.
- **Costs** keep the current model, a share of the VAT-inclusive price. **Builder** sets new ratios: laptops 0.80, printers 0.70 (ink 0.40), networking 0.58.
- **Stock variety**: every sellable product gets a stock profile (`deep`, `standard`, `lean` or `slow`) that sets its opening stock, restock batch and how often it is restocked. A few products are not restocked in the last weeks, so they run out by themselves. At the end of the seed, at least 3 products are sold out, at least 5 are low (1–5 left) and at least 5 have more than 150. The existing scenario products (limited, low-stock, sold-out, discontinued, spotlight) and their SKUs stay exactly as they are.
- **Kept**: all 55 current SKUs, slugs and names, the scenario SKUs, the naming rules in `scripts/catalogue_data.py`, and the specs rule (each category has its own labels; values are invented but plausible, with no claim the shop can't stand behind).

### Product photos (generated)

**Owner**: every product, old and new, gets a photo generated by OpenAI's image model through the local Codex CLI, in one consistent style. The Unsplash and Pexels photos are retired. Generated files are **committed** as WebP under `assets/product-photos/`, so a fresh clone can reset the database without downloads.

- **Style guide** (one for all): a single product on a seamless pale-grey studio backdrop (#f5f5f7), soft even studio light with a gentle shadow below, a three-quarter view from slightly above, 4:3 at 1600×1200, product filling about 70% of the frame. **No text, logos, brand marks or legible screen content**; screens show a soft abstract gradient. Colours as the product name says (Grey, Black, White, Silver).
- **Count**: 1 photo per product. Spotlight and featured products get 3 (hero, side or detail, in use on a desk), as today.
- **Format**: WebP, quality 82, at most 1600 px wide, about 80 KB each. Named `<slug>-<position>.webp`.
- **Provenance**: the manifest records `licence: "Generated for CommerceLab"` and `credit: "OpenAI image model via Codex"`, so the images table still says where each image came from.
- **Owner approval**: a contact sheet of every generated photo, `docs/reviews/2026-11-24-product-photos.html`, is approved before the photos are wired into the seed. Rejected photos are regenerated.
- **Pipeline**: `scripts/image_manifest.json` lists local files (`path` instead of `download_url`). `image_manifest.cached_bytes` reads and hash-checks from `assets/product-photos/`. `scripts/fetch_images.py` and `.cache/images` are removed, along with their use in `reset_db`, Playwright and the Compose smoke test.

### No simulator

**Owner**: no order simulator. The dashboard moves when someone checks out in the storefront.

### One-off reseed (`scripts/reseed_docker.sh`)

**Owner**: a one-off shell script. The Compose database's port is not published and the container has no image cache, so:

1. Refuse unless run from the repo root with Compose up, and ask for a typed confirmation: it **replaces all data in the Compose database**. Apply `roles.sql` in the Compose database and set both role passwords there. A restore with `--no-owner` keeps the `GRANT`s only if the roles already exist.
2. Run `scripts.reset_db` natively against the native `commercelab` database (new schema plus seed, images from `.cache/images`).
3. `pg_dump -Fc` it to a file outside the repo.
4. Stop `web` and `api`; in the `db` container drop the `auth` schema and drop and recreate the `public` schema; `pg_restore --single-transaction --exit-on-error`, ownership mapped to the Compose user.
5. Verify row counts match the native source.
6. Start `api` and `web`, then run `create-admin` against the Compose stack.

`scripts/check_shop_schema.py` must also require the new auth tables, or the API won't start after a partial restore.

## Configuration

New settings, all in `.env.example` and `compose.yaml`:
`BETTER_AUTH_SECRET`, `BETTER_AUTH_URL` (web); `DATABASE_URL` (web, as `commercelab_auth`); `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE` (api, whose `DATABASE_URL` becomes `commercelab_api`); `COMMERCE_API_DB_PASSWORD`, `COMMERCE_AUTH_DB_PASSWORD` (Compose).

## Testing

Test first, as everywhere in this repo.

- **Metrics** (`tests/analytics/`): small hand-built datasets with exact expected pence for each definition above, including category filtering of mixed orders, refund allocation, empty windows (no division by zero), London day boundaries across the clock change, and the comparison window. Property: revenue under each category filter sums to revenue under "All".
- **Auth**: valid token → 200; missing, expired, wrong signature, wrong algorithm (`none`, HS256), wrong issuer or audience → 401; JWKS refetch on unknown `kid`. Mutation-check `require_admin` by removing it and watching tests fail.
- **Public contract**: no public route's schema gains `unit_cost` or margin (extend the existing check).
- **Roles**: as `commercelab_auth`, reading `orders` (or any `public` table) fails with "permission denied"; as `commercelab_api`, reading `auth."user"` or `auth.jwks` fails the same way. A full checkout and `LISTEN` succeed as `commercelab_api`, so its grants are enough.
- **Notify**: a committed checkout produces one notification; a rolled-back one produces none. These need committed transactions, like the race tests.
- **Seed**: deterministic for a pinned `(seed, end date)`; invariants (`assert_all_hold`) pass; the scenarios still hold; pattern sanity (night hours quieter than evening).
- **e2e** (Playwright): sign in; dashboard renders; place an order in the shop in a second page and see the feed and revenue update within 5 s; category filter changes the figures; signed-out `/admin` redirects; FastAPI `/admin/dashboard` without a token is 401.

## Left to the builder

Chart library (draws only; data arrives ready); component structure within layout A; exact JWKS cache lifetime; how the SSE relay is implemented in Next.js route handlers; the address and name word lists; seed weight values within the patterns above.

## Docs to update when built

`docs/architecture.md` (§7 frontend DB access, new admin and analytics sections, §8 scripts, §11 "Not built yet"), `AGENTS.md` (determinism rule, commands, where things are), `README.md` (admin sign-in, reseed).
