### PROJECT SUMMARY 

**CommerceLab**, an all-in-one e-commerce system with a seeded, functioning storefront that can evolve towards a real business without rewriting the core domain logic. The goal is not to collect frameworks: it is to demonstrate design decisions, controlled experiments, invariants, failure handling and tests.

The application should support:

- Product catalogue and storefront, carts and checkout
- Orders, inventory, simulated payments, refunds and stock movements
- An operational **PostgreSQL** database as the sole source of truth
- A **DuckDB** analytical component for read-only consumption of operational data and heavier analytics
- **pandas** for analysis, **NumPy** for simulation/forecasting, **Matplotlib** for visualisation
- A Next.js/React frontend talking to a Python/FastAPI backend
- Deterministic seeded data and tests that prove correctness
- A possible future AI assistant using function/tool calling (provider/framework not yet selected)

**Learning objective:** build the system largely in Python to practise functions, loops, conditionals, modules, exceptions, SQL, pandas, NumPy, Matplotlib, tests and system design — and be able to explain why every significant component exists.

## Status

The backend, the Next.js storefront (catalogue, bag with "In bag" indicators,
customer accounts and order history, one-page guest/signed-in checkout with
retry-safe payment, order page) and the role-protected admin dashboard (sign-in,
live metrics, order aftercare) are built. DuckDB and forecasting come later.
How it works: [`docs/architecture.md`](docs/architecture.md).

## Running it natively on a Mac

**You need:** PostgreSQL 17 running locally, [uv](https://docs.astral.sh/uv/), and Node (with npm).

```bash
# 1. Backend setup (repo root)
uv sync
cp .env.example .env                       # optional: the defaults work with a local `commercelab` database
uv run python -m scripts.reset_db          # creates the database, applies the schema, seeds the demo data

# 2. Run the API (http://127.0.0.1:8000, docs at /docs)
uv run uvicorn commercelab.main:app --reload --timeout-graceful-shutdown 3

# 3. Run the storefront (second terminal, http://127.0.0.1:3000)
cd frontend
npm ci                                     # if the default npm cache misbehaves: npm ci --cache /tmp/npm-cache
API_URL=http://127.0.0.1:8000 npm run dev  # API_URL is the default; it is read on the server only
# The admin dashboard is at http://127.0.0.1:3000/admin. Its sign-in also needs, for the web app:
#   BETTER_AUTH_URL=http://127.0.0.1:3000
#   DATABASE_URL=postgresql://commercelab_auth@localhost/commercelab
```

`reset_db` drops and recreates every table. It **refuses** to run unless
`APP_ENV=demo` and the database is named `commercelab` or ends in `_e2e`, so it
can't touch a real database or the `_test` one. Image bytes are stored in PostgreSQL
and come from the committed photos in `assets/product-photos/`: a missing file stops `reset_db` before it changes anything.

Settings come from the environment or `.env` (see `.env.example`). One is worth
knowing: `SIMULATED_DECLINE_PERCENT` (default 5) is the share of payments the
demo payment provider declines, so you can see the declined-card flow. Set it to
`0` for a run with no surprises (the e2e tests do).

## Running the existing shop in Docker

After the one-time transfer below, run `docker compose up --build` once from the repo root
after pulling this branch (the old images have no Better Auth and no `/admin`); later runs
can use `docker compose up`. Open http://127.0.0.1:3000 for the shop (admin at /admin) or http://localhost:8000/docs for the API.
Use Ctrl-C or `docker compose down` to stop. Keep using the same Compose project
name so it reattaches the same database volume. **`docker compose down -v` deletes this copy of the shop.** If a host port is occupied, stop the native
server or set `WEB_HOST_PORT` and `API_HOST_PORT` in your local environment.

### First transfer from native PostgreSQL 17

Start Docker Desktop. Press Ctrl-C in the terminals running the native
storefront and API. Stop other shop writers, including reconciliation. Keep native PostgreSQL running until verification is
complete. Use PostgreSQL 17 client tools on the Mac. These commands assume the
native database is `postgresql://localhost/commercelab`; set `SHOP_SOURCE_DSN`
if yours differs.

Set `COMMERCE_DB_PASSWORD`, `COMMERCE_API_DB_PASSWORD`, `COMMERCE_AUTH_DB_PASSWORD`
and `BETTER_AUTH_SECRET` once in your gitignored root `.env`. To add random values
without displaying them, run this from the repository root.

```bash
(umask 077
 for v in COMMERCE_DB_PASSWORD COMMERCE_API_DB_PASSWORD COMMERCE_AUTH_DB_PASSWORD; do
   grep -qs "^$v=." .env || printf '\n%s=%s\n' "$v" "$(openssl rand -hex 32)" >> .env
 done
 grep -qs '^BETTER_AUTH_SECRET=.' .env || printf '\nBETTER_AUTH_SECRET=%s\n' "$(openssl rand -base64 32)" >> .env)
```

The shop (not the `commercelab` owner) connects as two limited roles,
`commercelab_api` and `commercelab_auth`. The transfer below creates them and sets
their passwords before restoring, and it restores the grants with the data. The
native database must have the current schema (`uv run python -m scripts.reset_db`).
To replace the Compose database with a freshly generated shop plus your first admin
instead, see [Admin sign-in and reseeding](#admin-sign-in-and-reseeding).

`COMMERCE_AUTH_DB_PASSWORD` is placed inside a connection URL, so it must be URL-safe
(`openssl rand -hex 24` is). Keep `COMMERCE_DB_PASSWORD`, `COMMERCE_API_DB_PASSWORD` and
`COMMERCE_AUTH_DB_PASSWORD` with the volume: PostgreSQL stores them on first
initialisation, so changing `.env` later does not change the database. The transfer below creates a private backup directory
under your home directory. It aborts on an occupied target or a verification
difference. Leave the native writers stopped until the comparison succeeds.

```bash
(
  set -eu
  umask 077
  source_dsn=${SHOP_SOURCE_DSN:-postgresql://localhost/commercelab}
  backup_dir=$(mktemp -d "$HOME/commercelab-transfer.XXXXXXXX")
  echo "Local backup directory: $backup_dir"
  pg_dump --format=custom --file="$backup_dir/shop.dump" --dbname="$source_dsn"
  docker compose up -d --wait db
  db_exec() { docker compose exec -T db "$@"; }
  target_sql() { db_exec psql -X -v ON_ERROR_STOP=1 -U commercelab -d commercelab "$@"; }
  objects=$(target_sql -Atc "SELECT count(*) FROM pg_class c JOIN pg_namespace n
    ON n.oid=c.relnamespace WHERE n.nspname='public'")
  if [ "$objects" != 0 ]; then
    echo "Restore stopped: the target already contains relations." >&2
    exit 1
  fi
  set -a; . ./.env; set +a
  target_sql < commercelab/data/roles.sql
  printf "ALTER ROLE commercelab_api PASSWORD '%s';\nALTER ROLE commercelab_auth PASSWORD '%s';\n" \
    "$COMMERCE_API_DB_PASSWORD" "$COMMERCE_AUTH_DB_PASSWORD" | target_sql >/dev/null
  db_exec pg_restore -U commercelab -d commercelab --single-transaction \
    --exit-on-error --no-owner --role=commercelab < "$backup_dir/shop.dump"

  cat > "$backup_dir/verify.sql" <<'SQL'
SELECT (SELECT count(*) FROM products), (SELECT count(*) FROM orders),
       (SELECT count(*) FROM images);
SELECT status, count(*), sum(total) FROM orders GROUP BY status ORDER BY status COLLATE "C";
SELECT product_id, on_hand, reserved, available FROM product_availability ORDER BY product_id;
SELECT sha256, encode(sha256(data), 'hex') FROM images ORDER BY sha256 COLLATE "C";
SQL
  psql -X -v ON_ERROR_STOP=1 -At -d "$source_dsn" < "$backup_dir/verify.sql" > "$backup_dir/native"
  target_sql -At < "$backup_dir/verify.sql" > "$backup_dir/docker"
  cmp "$backup_dir/native" "$backup_dir/docker"
  echo "Verified the transfer. Start the shop with docker compose up --build."
)
```

After cutover, new orders and stock changes go to Docker. Retain the original
database and dump. If startup reports missing relations, check the selected
project and volume, then inspect the transfer result. A complete schema with
zero products starts normally.

Run `scripts/compose_smoke.sh` to rehearse a transfer, place an order and test
restart persistence on a disposable project using synthetic data and separate
ports. Docker disk I/O errors on the external drive require stopping the run
and checking the drive before retrying.

## Admin sign-in and reseeding

The admin dashboard is at `/admin` on the storefront. Create the first staff
account (a username without hyphens; `ADMIN_USERNAME`, `ADMIN_EMAIL` and
`ADMIN_PASSWORD` can be set in `.env` or passed via flags/prompt), connecting
as the auth role:

```bash
DATABASE_URL=postgresql://commercelab_auth@localhost/commercelab \
  npm --prefix frontend run create-admin -- --username <name>
```

Natively, run the API with `AUTH_JWKS_URL`, `AUTH_ISSUER` and `AUTH_AUDIENCE` set (see
`.env.example`) and the storefront with `DATABASE_URL`, `BETTER_AUTH_SECRET` and
`BETTER_AUTH_URL`. Then sign in with email and password at `/sign-in` (or go
straight to `/admin`, which redirects to `/sign-in?next=%2Fadmin`).

**One-off Docker reseed.** To replace the Compose database with a fresh seed-42 shop
(history ending yesterday) and your admin, set the passwords and secret above in
`.env`, start the database (`docker compose up -d --wait db`), then:

```bash
bash scripts/reseed_docker.sh --dry-run --admin <name>   # print the steps
bash scripts/reseed_docker.sh --admin <name>             # asks you to type 'replace'
```

It rebuilds the native database, creates the admin there, dumps it, restores it into
Compose, checks the counts and grants, and rebuilds and restarts `api` and `web`. The dump path is
printed at the end.

## Tests and checks

```bash
# Backend (repo root). Needs local PostgreSQL; the commercelab_test database is created and rebuilt automatically.
uv run pytest -q
uv run ruff check .

# Frontend (from frontend/)
npm test                  # unit tests (vitest)
npm run typecheck         # regenerates lib/api-types.ts, fails if it changed, then tsc
npm run lint
npm run e2e               # Playwright against the real backend; builds the app first (slow)
```

`npm run e2e` starts its own backend on its own database, so it never touches
your dev data. To run two copies at once, give each its own database and ports:

```bash
E2E_DATABASE_URL=postgresql://localhost/commercelab_mine_e2e E2E_API_PORT=8140 E2E_WEB_PORT=3140 npm run e2e
```

(`E2E_API_PORT` defaults to 8100 and `E2E_WEB_PORT` to 3100; the backend-down
check uses the web port plus one. The database name must end in `_e2e`.)

**After any change to `commercelab/api/models.py` or a route,** regenerate the
contract, then the frontend types. A test fails until you do:

```bash
uv run python -m scripts.export_openapi   # rewrites openapi.json
cd frontend && npm run gen:api            # rewrites lib/api-types.ts
```

Other scripts include `uv run python -m scripts.seed` for disposable demo data
and `uv run python -m scripts.reconcile --dry-run` for charge and refund
recovery candidates. Run reconciliation without `--dry-run` to look up
charges and resume committed refunds with the same attempt keys. The command
prints separate payment and refund results.

For the Compose shop, use `docker compose exec -T api python -m scripts.reconcile --dry-run`
to check candidates from the API container.

## Upgrade an existing shop for order aftercare

With the API and web writers stopped, take a PostgreSQL custom-format dump as
the database owner. Restore it to a disposable database and verify orders,
order tokens, refunds, inventory, and auth rows before rehearsing the upgrade.
For Compose, take the dump via the existing `db` service so it comes from the
named shop volume.

Apply the upgrade as database owner with the intended DSN explicitly selected.

```bash
psql -X -v ON_ERROR_STOP=1 --dbname="$SHOP_OWNER_DSN" \
  -f commercelab/data/2026-12-11-order-aftercare.sql
```

For Compose, pass the same SQL through the PostgreSQL owner connection in
`docker compose exec -T db`. Verify with `python -m scripts.check_shop_schema`
using the API role and compare shop and auth data before starting the upgraded
app. The SQL is transactional and can be rerun on an already upgraded shop. If
cutover fails, restore the verified pre-upgrade dump to recover the old
snapshot before restarting the prior app. For a disposable database, use the
existing reset path, which includes the current schema.

`CANCEL_UNDO_MINUTES` defaults to 30. The deadline is saved on each request,
so changing the setting affects future requests.

## Upgrade an existing shop for customer accounts

With the API and web writers stopped, apply the additive, idempotent upgrade as
database owner (pre-existing staff rows in `auth."user"` are promoted to
`'admin'` only when the `role` column does not yet exist):

```bash
psql -X -v ON_ERROR_STOP=1 --dbname="$SHOP_OWNER_DSN" \
  -f commercelab/data/2026-12-17-customer-accounts.sql
```

Verify with `python -m scripts.check_shop_schema` using the API role before
restarting the upgraded app.

## Upgrade an existing shop for admin insights (lead times)

Apply the idempotent upgrade as database owner to add `products.lead_time_days`
(backfilling category defaults only when the column does not yet exist):

```bash
psql -X -v ON_ERROR_STOP=1 --dbname="$SHOP_OWNER_DSN" \
  -f commercelab/data/2026-12-17-product-lead-times.sql
```


## Architectural principles

1. **Modular monolith:** one Python backend with logical modules, not microservices by default.
2. **Thin `main.py`:** initialise/register the API; no business logic or ad hoc SQL inside it.
3. **Clear ownership:** order rules in `orders.py`, stock rules in `inventory.py`, connections/transactions in `db.py`, analytics in `analytics/`.
4. **One operational source of truth:** PostgreSQL owns customers, products, orders, payments, stock and refunds. DuckDB never writes operational records back into PostgreSQL.
5. **Analytical freshness is explicit:** live Postgres queries and cached DuckDB reports must not be confused. A read-only DuckDB-to-Postgres connection does *not* guarantee a persisted DuckDB copy is current.
6. **Incremental work where justified:** update only affected analytical records/partitions, with durable checkpoints, replay safety and reconciliation.
7. **Tests before claims:** every interesting engineering choice gets an invariant, a test scenario and a measurable result.
8. **Keep the initial implementation understandable:** no Kafka, Redis, Kubernetes, extra services or abstractions without a concrete need.
9. **Demo/live separation:** seeded data, fake payments and development users isolated from real environments.

## Architecture Diagram

```mermaid
flowchart TD
    UI["Next.js storefront (admin dashboard later)"]
    API["main.py / FastAPI routes"]
    MODELS["models.py / validation"]
    CAT["catalogue.py"]
    ORD["orders.py"]
    INV["inventory.py"]
    PAY["payments.py"]
    DB["db.py / transactions"]
    PG[("PostgreSQL: source of truth")]
    SCHEMA["db.sql / initial schema"]
    SEED["scripts/seed.py"]
    SYNC["analytics/sync.py"]
    DUCK["analytics/duck.py"]
    DDB[("DuckDB analytical state")]
    SALES["analytics/sales.py / pandas"]
    FORECAST["analytics/forecasting.py / NumPy"]
    CHARTS["analytics/charts.py / Matplotlib"]

    UI <-->|HTTP/JSON| API
    API --> MODELS
    API --> CAT
    API --> ORD
    API --> SALES
    API --> FORECAST
    API --> CHARTS
    ORD --> INV
    ORD --> PAY
    CAT --> DB
    ORD --> DB
    INV --> DB
    DB <--> PG
    SCHEMA -.->|setup| PG
    SEED --> DB
    PG -->|read committed changes| SYNC
    SYNC --> DUCK
    DUCK <--> DDB
    SALES --> DUCK
    FORECAST --> DUCK
    SALES --> CHARTS
    FORECAST --> CHARTS
```

## Decisions still to settle

- [x]  Table DDL, monetary amounts and VAT (see `docs/architecture.md`) and refund accounting
- [x]  Direct SQL with psycopg 3
- [x]  Guest checkout with an idempotency key; reservations expire after `RESERVATION_HOLD_MINUTES` (default 15)
- [ ]  DuckDB storage mode: live Postgres queries, persisted snapshots or hybrid; thresholds for caching
- [ ]  Safe change-capture mechanism and checkpoint order (avoid losing late-committing changes)
- [x]  Storefront built after the core order logic
- [ ]  API chart format (JSON chart data versus generated PNG/SVG)
- [ ]  Deployment provider and real payment integrations (deferred; staff and customer authentication are built)
