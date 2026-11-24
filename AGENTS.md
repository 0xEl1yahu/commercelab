# AGENTS.md: CommerceLab

CommerceLab is a learning project: an e-commerce system for an invented
computer, IT and office-equipment shop, built so it **feels completely real**.

- **Backend:** Python FastAPI, with PostgreSQL as the single source of truth.
- **Storefront and admin dashboard:** Next.js, in `frontend/`. Built and merged into `main`. Staff sign in with Better Auth; the dashboard reads FastAPI's `/admin/*`.
- **Analytics:** `commercelab/analytics/` (pandas) feeds the dashboard. DuckDB is later.

The owner cares most about the design; the backend exists to give the design
real data.

## Scope: how much rigour

The goal is a shop and an admin dashboard that **work on fake data** and look
real. Scope every task to that.

- **Build what makes the feature work and look right,** and add more only when the owner asks.
- **Keep the rules below.** Correct money, stock, orders and the public/admin data boundary are what make the data feel real.
- **Verify proportionately.** Unit tests for each task, one end-to-end Playwright pass for each feature, and screenshots where the design is the deliverable.
- **Review lightly.** One fresh reviewer per task on a mid-tier model, checking that it works and matches the spec. Use the strongest model for auth and anything that touches cost or margin data. The controller checks small review fixes itself.
- **Report at milestones,** or when a decision is needed.
- **When in doubt, take the cheaper option** and say so in one line.

## Where things are

| Path | What lives there |
|---|---|
| `commercelab/data/db.sql` | The whole schema (shop tables, schema `auth`, triggers, grants). A dev script that drops and recreates every table |
| `commercelab/data/roles.sql` | The `commercelab_api` and `commercelab_auth` roles, idempotent, run before `db.sql` |
| `commercelab/data/db.py` | Connections and the pool |
| `commercelab/domain/` | The rules: `catalogue`, `inventory`, `orders`, `payments`, plus `pricing`, `cart`, `customers`, `images` |
| `commercelab/analytics/` | Admin dashboard figures: loading, windows, metrics, cache, live activity |
| `commercelab/api/` | HTTP only: `models.py` (the public contract), `routes/`, `errors.py` (exception → status) |
| `scripts/` | `seed`, `reconcile`, `reset_db`, `export_openapi`, `reseed_docker.sh` |
| `assets/product-photos/` | The committed generated product photos `reset_db` loads |
| `tests/` | Mirrors the packages. Shared rules in `tests/support/invariants.py`, builders in `tests/support/fakes.py` |
| `frontend/` | The Next.js storefront: `app/` routes, `lib/` pure logic, `e2e/` Playwright tests |
| `docs/architecture.md` | How the system works, as built. **Read before changing domain code** |
| `docs/superpowers/specs/` | Approved designs: what to build and why |
| `docs/superpowers/plans/` | Implementation plans, the execution record, `frozen-paths.txt` (retired) |

## Commands

```bash
uv sync                                   # install
uv run pytest -q                          # every test; needs local PostgreSQL 17
uv run ruff check .                       # lint
uv run python -m scripts.seed             # deterministic demo data (seed 42), APP_ENV=demo only
uv run uvicorn commercelab.main:app --reload --timeout-graceful-shutdown 3   # open SSE streams otherwise block shutdown
uv run python -m scripts.reconcile --dry-run
uv run python -m scripts.reset_db         # dev/e2e database to seed 42; refuses unless demo and `commercelab` or `*_e2e`
uv run python -m scripts.export_openapi   # after any api/models.py change; a test enforces it
bash scripts/reseed_docker.sh --admin <name>   # one-off: replace the Compose database (--dry-run first)
```

Frontend, from `frontend/` (`npm ci`, with `--cache /tmp/<dir>` if the default cache errors):

```bash
npm run dev          # API_URL=http://127.0.0.1:8000 by default, server-side only
npm test             # vitest unit tests
npm run typecheck    # regenerates lib/api-types.ts, fails if it changed, then tsc
npm run lint
npm run e2e          # real backend and its own database; E2E_DATABASE_URL, E2E_API_PORT, E2E_WEB_PORT for parallel runs
npm run gen:api      # openapi.json -> lib/api-types.ts
npm run create-admin -- --username <name>   # staff account; DATABASE_URL as commercelab_auth, ADMIN_PASSWORD or a prompt
```

Tests use `commercelab_test`, which is created and rebuilt automatically. Its
name must end in `_test`. Settings come from the environment or `.env` (see
`.env.example`).

## Rules the code depends on

**Ownership:**
- **PostgreSQL is the single source of truth.** That covers products, stock, customers, orders, payments, and **image bytes** (content-addressed by sha256). There is no second store.
- **Business rules live in Python.** Prices, totals, VAT (`gross ÷ 6`, rounded half up), stock bands, quote clamping and order state are all computed in `commercelab/domain/`. The frontend renders what the API returns, and validates input only as a convenience.

**Data on the wire:**
- **Money** is `NUMERIC(12,2)` in GBP, tax-inclusive. It is a `Decimal` in Python and a **string** in JSON.
- **Margin, cost and raw stock appear only under `/admin/*`, behind the JWT.** FastAPI runs as the `commercelab_api` role, Next.js as `commercelab_auth` (auth schema only).
- **The public API exposes only customer-facing data.** Never `unit_cost`. Product responses show stock bands only, never the raw `available` count; the 409 stock error and the cart quote reveal how many can be bought (up to 100), by design. Orders are reached only by their `public_token`.

**Transactions and concurrency:**
- **The transaction rule.** Pooled connections run in autocommit. Domain functions take a `conn` and wrap their writes in `with conn.transaction():`. In tests, the `conn` fixture opens an outer `transaction(force_rollback=True)`, so those blocks become savepoints and nothing commits. See `docs/architecture.md` §3.
- **Check inside the change.** Concurrency is decided by the statement itself: `UPDATE … WHERE <condition> RETURNING`, `INSERT … ON CONFLICT`. Read-then-write is avoided. See §4.
- **Checkout.** The payment provider is called with **no transaction open**. A timeout is `unknown`, never `failed`. Retries reuse the idempotency key, and reconciliation asks with `lookup()`, never `charge()`. See §5.

**Repeatable results:**
- **Determinism.** The same `(seed, end date)` gives identical rows; `reset_db` defaults the end date to yesterday. Sorting is locale-proof (`COLLATE "C"`, with an id tie-break).

## How work is done (process engineering)

A feature moves through these steps, sized to the "Scope" section above. The
skills named are the superpowers plugin's. A small change can skip from a short
agreed design straight to the work.

1. **Brainstorm** (`superpowers:brainstorming`): understand intent, show mockups, agree the approach.
2. **Spec**, in `docs/superpowers/specs/`: intent, goals, non-goals and decisions, each marked as the owner's or the builder's call. A builder-check subagent reads it before the owner approves.
3. **Plan** (`superpowers:writing-plans`), in `docs/superpowers/plans/`: files, signatures and test names. Name tasks by what they do, so inserting one doesn't renumber the rest.
4. **Contract freeze**: one task fixes the schema, API models and `openapi.json` before the frontend builds against them.
5. **Build and review**: one task at a time, each followed by a fresh reviewer given the diff and the task, never the builder's summary (see "Scope" for how heavy).
6. **Merge gate**: the full test command, including one e2e run, on the finished branch.

How the code is written:
- **Test first.** Write the test, watch it go **red**, implement, then watch it go green.
- **Mutation-check only the key mechanisms** (idempotency, unknown payments, reconciliation, the auth check): break the code deliberately and confirm a test catches it.
- **Race tests force the worst-case timing** where concurrency matters. They wait on `pg_stat_activity` until the second connection shows `wait_event_type = 'Lock'`. They don't sleep.
- **Shared invariants** (`assert_all_hold`) run after any test that changes stock, orders or payments.

What the owner decides:
- **Approval points:** the spec, the plans, the product-photo contact sheet, and when a finished branch goes into `main`.
- **Commits, pushes and merges happen when the owner asks.** Branch before committing on `main`. Once the owner says to merge, an agent merges the branch into `main` locally, after the full test gate passes on the merged result.
- **A contract problem** (schema, `api/models.py`, `openapi.json`) is fixed at the source and never worked around.

## History: how the storefront was built

The storefront was built in phases by parallel streams on `sf/<stream>` branches
under the `storefront` integration branch, with frozen contracts, per-stream
sandboxes, then native builds. None of that applies any more: the build is
merged and nothing is frozen. The full account is in
`docs/superpowers/plans/2026-11-21-storefront-execution.md`.

## Conventions

- **Tone of shop copy:** short, plain and confident. It promises only what the system does, so no confirmation emails and no delivery dates.
- **Brands are invented:** Halden, Marlow, Tessel, Kestrel, Aster, Orrin, Corda, Lumi, Varden, Fennick, Solvig, Wrenley, Wolden and Kelda. A new name is web-searched first to make sure it isn't a real electronics or office brand.
- **Product photos are generated** with OpenAI's image model through the Codex CLI, in one studio style (pale-grey backdrop, no text or logos), and committed as WebP under `assets/product-photos/`. The owner approves a contact sheet before they go into the seed.
- **Research tools:** Firecrawl is for design research only. Use WebSearch and WebFetch for docs and facts, and `npm view` for package versions.
