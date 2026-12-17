# Customer Accounts, Sign-In, and Role Enforcement Plan

**Goal**

Add customer accounts (sign-up, sign-in, sign-out, `/account` order history, and `/checkout` contact prefill) while enforcing strict `customer` vs `admin` role separation across PostgreSQL, Better Auth, Next.js (`proxy.ts`, Server Components, `/api/*` relays), and FastAPI — keeping the codebase lean with zero unnecessary contract debt and `frontend/app/globals.css` frozen.

**Architecture**

One Better Auth instance in schema `auth` with a server-controlled `role` column (`'customer' | 'admin'`, default `'customer'`). Signed-in accounts (both customers and admins) get their own isolated row in `public.customers` keyed by `auth_user_id` via partial unique indexes, preserving `commercelab_api` / `commercelab_auth` schema isolation and never exposing prior guest orders. FastAPI verifies EdDSA JWTs including `role` (`403` for customer on `/admin/*`, `401` for missing/forged tokens). Next.js enforces roles before minting or forwarding any admin JWT and adds a lightweight `proxy.ts` redirect gate.

**Tech stack**

PostgreSQL 17, psycopg 3, FastAPI, Pydantic, pytest, Next.js 16.4.6, Better Auth 1.7.28, Vitest, and Playwright.

**Spec**

[Customer accounts design](../specs/2026-12-17-customer-accounts-design.md)

---

## Global constraints

- **`frontend/app/globals.css` is frozen.** Do not edit it; reuse existing design tokens and utilities (enforced by `no-literal-colours` and `storefront-colours.test.ts`).
- **Schema/role boundary stays intact:** `commercelab_api` never reads `auth` table data; `commercelab_auth` never reads `public`. `scripts/check_shop_schema.py` checks `auth."user".role` via `pg_catalog.pg_attribute`.
- **Single new FastAPI endpoint:** `GET /me/orders` (returning `{ phone, items, total, limit, offset }`, `limit` `0..50`) serves both `/account` and `/checkout` prefill. No separate `GET /me/profile` or Next.js `/api/account/*` proxy routes.
- **Zero raw JWTs in the browser:** `/token` and `set-auth-jwt` remain disabled; Next.js relays ignore any client-supplied `Authorization` header.
- **Test first, review every task:** Fresh reviewer per task; use the strongest model for auth, role enforcement, and migration tasks. Mutation-check the FastAPI `require_admin` role check.
- **Commits, pushes, and merges happen only when the owner asks.**

---

## Review focus

| Failure or boundary | Owning test |
|---|---|
| Re-running additive migration promotes customers to `admin` | `test_customer_accounts_upgrade_is_idempotent_and_preserves_roles` |
| `commercelab_api` fails Compose preflight on `auth."user".role` | `test_check_shop_schema_passes_as_api_role` |
| Forged/tampered/downgraded JWT accepted by FastAPI | `test_token_injection_and_forgery_rejected` |
| Valid customer JWT accesses any FastAPI `/admin/*` endpoint | `test_customer_jwt_forbidden_on_every_admin_route` (mutation-checked) |
| Client-injected `Authorization` header or customer session passes `/api/admin/*` | `admin-relays.test.ts` + `accounts.spec.ts` |
| Sign-up with guest's email exposes guest's past orders | `test_account_signup_isolated_from_guest_orders` + `accounts.spec.ts` |
| Customer sign-up / update-user attempts `role: "admin"` | `accounts.spec.ts` (privilege escalation check) |
| Wrong password sets session or leaks account existence | `accounts.spec.ts` (wrong-password checks) |
| Prefill overwrites locked `sessionStorage` checkout retry | `checkout-attempt.test.ts` + `accounts.spec.ts` |

---

## File map

| Area | Modify or reuse | Create |
|---|---|---|
| Schema & upgrade | `commercelab/data/db.sql`, `scripts/check_shop_schema.py` | `commercelab/data/2026-12-17-customer-accounts.sql` |
| Backend auth, domain, API | `commercelab/api/admin_auth.py`, `models.py`, `routes/admin.py`, `routes/orders.py`, `commercelab/domain/customers.py`, `orders.py`, `openapi.json` | *(none)* |
| Frontend auth, middleware, relays | `frontend/lib/auth-config.ts`, `admin-api.ts`, `types.ts`, `api-types.ts`, `frontend/scripts/create-admin.ts`, `frontend/next.config.ts`, `frontend/app/api/admin/*/route.ts`, `frontend/app/api/checkout/route.ts` | `frontend/proxy.ts` |
| Frontend UI (`globals.css` frozen) | `frontend/components/shell/site-header.tsx`, `frontend/app/admin/page.tsx`, `frontend/app/admin/orders/[reference]/page.tsx`, `frontend/app/admin/sign-in/page.tsx`, `frontend/app/checkout/page.tsx`, `frontend/components/checkout/checkout-form.tsx` | `frontend/app/admin/forbidden.tsx`, `frontend/app/sign-in/page.tsx`, `frontend/app/sign-up/page.tsx`, `frontend/app/account/page.tsx`, `frontend/components/account/auth-form.tsx` |
| Tests & docs | `tests/data/test_schema.py`, `test_roles.py`, `tests/scripts/test_check_shop_schema.py`, `tests/api/test_admin_auth.py`, `test_admin_routes.py`, `test_order_routes.py`, `tests/domain/test_customers.py`, `test_orders.py`, `frontend/lib/auth-config.test.ts`, `admin-api.test.ts`, `admin-relays.test.ts`, `frontend/scripts/create-admin.test.ts`, `docs/architecture.md`, `README.md` | `frontend/e2e/accounts.spec.ts` |

---

## Freeze the schema and HTTP contract

**Files and interfaces**

- `commercelab/data/db.sql`:
  - Add `"role" text not null default 'customer' constraint user_role_valid check ("role" in ('customer', 'admin'))` to `auth."user"`.
  - Add `auth_user_id TEXT` to `public.customers`; replace `customers_email_lower_idx` with `customers_guest_email_lower_idx` (`WHERE auth_user_id IS NULL`) and `customers_auth_user_id_idx` (`WHERE auth_user_id IS NOT NULL`).
- `commercelab/data/2026-12-17-customer-accounts.sql`: transactional, idempotent additive upgrade; gate `UPDATE auth."user" SET "role" = 'admin'` strictly on `auth."user".role` not yet existing.
- `scripts/check_shop_schema.py`: verify `public.customers.auth_user_id` and `auth.user.role` via `pg_catalog.pg_attribute` (works as `commercelab_api`).
- `commercelab/api/models.py`: add `AccountOrderSummaryOut(reference, token, status, payment_outcome, total, item_count, created_at)` and `AccountOrdersOut(phone, items, total, limit, offset)`.
- `commercelab/api/routes/admin.py` & `orders.py`: declare `403` on `/admin/*`, `401` on `POST /checkout`, and stub/declare `GET /me/orders` so OpenAPI contract freezes cleanly.
- Regenerate `openapi.json` and `frontend/lib/api-types.ts`.

- [x] Add red tests in `tests/data/test_schema.py`, `tests/data/test_roles.py`, and `tests/scripts/test_check_shop_schema.py` (role CHECK/default, partial unique indexes, idempotent double-run upgrade preserving existing staff as `'admin'` and new customers as `'customer'`, role isolation, `check_shop_schema` as `commercelab_api`).
- [x] Run `uv run pytest -q tests/data tests/scripts/test_check_shop_schema.py` and confirm red.
- [x] Implement `db.sql`, `2026-12-17-customer-accounts.sql`, `check_shop_schema.py`, `models.py`, route response declarations, and regenerate `openapi.json` + `frontend/lib/api-types.ts`.
- [x] Run `uv run pytest -q tests/data tests/scripts/test_check_shop_schema.py tests/api/test_openapi_export.py` and `cd frontend && npm run typecheck`. Review with strong model.

---

## Enforce JWT roles and token security in FastAPI

**Files and interfaces**

- `commercelab/api/admin_auth.py`:
  - `AuthPrincipal(user_id: str, role: Literal["customer", "admin"], expires_at: datetime)` (keep `AdminPrincipal = AuthPrincipal` alias).
  - `TokenVerifier.verify(token)` requires `role` in `{"customer", "admin"}` in addition to `alg == "EdDSA"`, `kid`, `exp`, `iss`, `aud`, `sub`.
  - `require_auth(...) -> AuthPrincipal` (`401` on missing/invalid/forged token).
  - `optional_auth(...) -> AuthPrincipal | None` (`None` only when `authorization is None`; `401` on empty/malformed/forged header).
  - `require_admin(principal: Authenticated) -> AuthPrincipal` (`403` when `principal.role != "admin"`).
  - Export `Admin`, `Authenticated`, `OptionalAuth`.

- [x] Add red tests in `tests/api/test_admin_auth.py` and `tests/api/test_admin_routes.py`:
  - Token injection & forgery matrix: `alg: "none"`, `HS256` downgrade, tampered payload, attacker-signed `role: "admin"`, unknown `kid`, expired, wrong `iss`/`aud`, missing/unknown `role` → all `401`.
  - `optional_auth` with `None` → `None`; with `""` or `"Bearer "` or forged token → `401`.
  - Valid customer JWT rejected with **`403`** across **every** `/admin/*` endpoint (`GET /admin/dashboard`, `GET /admin/events`, `GET /admin/orders/{ref}`, `POST /admin/orders/{ref}/fulfil`, `POST /admin/orders/{ref}/cancel`, `POST /admin/requests/{id}/approve`, `POST /admin/requests/{id}/decline`, `POST /admin/refunds/{id}/retry`), with zero `unit_cost`/margin/stock leaked.
- [x] Implement `commercelab/api/admin_auth.py` and update existing test helpers that mint JWTs to include `role: "admin"`.
- [x] Mutation-check `require_admin` (temporarily bypass the `role != "admin"` check, verify tests fail, restore) and run `uv run pytest -q tests/api`. Review with strong model.

---

## Link account customers and order history in the domain and API

**Files and interfaces**

- `commercelab/domain/customers.py`: extend `find_or_create(conn, contact, *, auth_user_id: str | None = None) -> int` (partial index `ON CONFLICT` for guest vs account; account branch updates `name`, `email`, `phone`).
- `commercelab/domain/orders.py`:
  - Extend `request_hash(customer_id, items, address, *, auth_user_id: str | None = None)` and `guest_checkout(..., auth_user_id: str | None = None)` in place.
  - Add `list_account_orders(conn, *, auth_user_id: str, limit: int = 20, offset: int = 0) -> dict` inside `read_snapshot(conn)` returning `phone`, `items` (`reference`, `token`, `status`, `payment_outcome`, `total`, `item_count = SUM(quantity)`, `created_at`), `total`, `limit`, `offset`.
- `commercelab/api/routes/orders.py`:
  - Wire `principal: OptionalAuth` into `POST /checkout`.
  - Wire `GET /me/orders` (`principal: Authenticated`, `limit: int = Query(20, ge=0, le=50)`, `offset: int = Query(0, ge=0)`, `Cache-Control: no-store`).

- [x] Add red tests in `tests/domain/test_customers.py`, `tests/domain/test_orders.py`, and `tests/api/test_order_routes.py` (concurrent `find_or_create` for account, guest/account email isolation, idempotency hash separation by `auth_user_id`, `GET /me/orders` pagination + `limit=0` phone fetch + empty state + `401` unauthenticated + `401` forged header on `POST /checkout` + `assert_all_hold`).
- [x] Implement domain and route changes; run `uv run pytest -q` and `uv run ruff check .`. Review.

---

## Configure Better Auth roles, `proxy.ts`, and server-side guards

**Files and interfaces**

- `frontend/lib/auth-config.ts`: enable `emailAndPassword` sign-up, add `user.additionalFields.role` (`defaultValue: "customer"`, `input: false`, `returned: true`), remove `"/sign-in/email"` from `disabledPaths` (keep `"/token"`, `"/is-username-available"`), add `role` and `email` to `jwt.definePayload`.
- `frontend/scripts/create-admin.ts`: persist `role = 'admin'` for created staff accounts.
- `frontend/next.config.ts`: enable `experimental: { authInterrupts: true }`.
- `frontend/proxy.ts`: `getSessionCookie(request)` fast redirect for `/admin/:path*` (excluding `/admin/sign-in`) and `/account/:path*`.
- `frontend/lib/admin-api.ts`: add `getSession`, `requireAuthenticatedSession`, `requireAdminSession` (calls `forbidden()` for non-admin), shared `bearerGet`, `authenticatedGet`, and enforce `session.user.role === "admin"` *before* `getToken()` in `adminToken`, `relayAdminMutation`, `GET /api/admin/dashboard`, and `GET /api/admin/events` (wrapping DB calls in `try/catch` → `502`, ignoring incoming `Authorization` headers).
- `frontend/app/api/checkout/route.ts`: ignore incoming `Authorization` header; when a session cookie is present, enforce trusted origin (`403` on mismatch), mint JWT via `sessionToken` (`502` on auth DB failure), and forward `Authorization: Bearer <jwt>`.

- [x] Add red Vitest tests in `frontend/lib/auth-config.test.ts`, `admin-api.test.ts`, `admin-relays.test.ts`, and `frontend/scripts/create-admin.test.ts` (including client-injected `Authorization` header tests, `403` for customer session on every `/api/admin/*` relay, `/api/checkout` CSRF + guest pass-through, `create-admin` role `'admin'`).
- [x] Implement changes and run `cd frontend && npm test && npm run typecheck && npm run lint`. Review with strong model.

---

## Build storefront sign-in, sign-up, account, checkout prefill, and admin forbidden UI

**Files and interfaces** (`frontend/app/globals.css` **untouched**)

- `frontend/app/admin/forbidden.tsx`: HTTP `403` "Staff access only" view with link to `/` and sign-out action.
- `frontend/app/admin/page.tsx` & `frontend/app/admin/orders/[reference]/page.tsx`: switch to `requireAdminSession()`.
- `frontend/app/admin/sign-in/page.tsx`: redirect to `/admin` only when `session.user.role === "admin"`; if signed in as customer, show clean notice + sign-out button.
- `frontend/components/account/auth-form.tsx`: shared client form (`mode: "sign-in" | "sign-up"`), `SignOutButton` (clears `commercelab.checkout-attempt.v1` + calls `router.refresh()`), `HeaderAuthLink` (`authClient.useSession()`), and safe relative `next` URL helper.
- `frontend/app/sign-in/page.tsx` & `frontend/app/sign-up/page.tsx`: thin server pages validating `?next=` and redirecting already-signed-in users.
- `frontend/app/account/page.tsx`: server-rendered profile + order history via `authenticatedGet("/me/orders")` + "Admin dashboard" link for admins.
- `frontend/components/shell/site-header.tsx`: mount `HeaderAuthLink` within existing right-side controls (preserving 52 px header height).
- `frontend/app/checkout/page.tsx` & `frontend/components/checkout/checkout-form.tsx`: when signed in, server-fetch `GET /me/orders?limit=0` (graceful fallback `phone = ""`) and pass `initialContact` used only when no `uncertainAttempt` is restored from `sessionStorage`.

- [x] Add unit tests for safe `next` validation and `CheckoutForm` prefill-vs-locked-attempt behavior.
- [x] Implement all UI files using only existing tokens in `globals.css` (plus retired `/admin/sign-in` into unified `/sign-in` and added client-side `InBagBadge`).
- [x] Run `cd frontend && npm test && npm run typecheck && npm run lint` (verifying `git diff frontend/app/globals.css` is empty). Review.

---

## End-to-end security verification, screenshots, and docs

**Files and interfaces**

- `frontend/e2e/accounts.spec.ts`:
  - Wrong-password tests (customer sign-in wrong password / unknown email; staff sign-in wrong password → generic error, no cookie).
  - Privilege-escalation & token-injection tests (`POST /api/auth/sign-up/email` with `role: "admin"`, `POST /api/auth/update-user` with `role: "admin"`, forged `Authorization: Bearer ...` on `/api/admin/dashboard` & `/api/admin/events`).
  - Customer sign-up → checkout (prefilled) → order appears in `/account` → opens `/orders/[token]`; prior guest order with same email does **not** appear.
  - Signed-in customer blocked (`403` / forbidden UI, no redirect loop) on `/admin`, `/admin/sign-in`, `/api/admin/dashboard`, `/api/admin/events`, and `/api/admin/orders/...`.
  - Signed-in admin accesses `/admin`, places an order on the storefront, and sees it in `/account`.
- Capture desktop screenshots of `/sign-in`, `/sign-up`, `/account`, and `/admin` (`403` forbidden view) if helpful, or verify visually on desktop (no phone screenshots).
- Update `docs/architecture.md` and `README.md` (including the additive upgrade command for existing shops).

- [x] Run full merge gate:
  - `uv run pytest -q`
  - `uv run ruff check .`
  - `cd frontend && npm test && npm run typecheck && npm run lint && npm run e2e` (`accounts.spec.ts`, `admin.spec.ts`, `shell.spec.ts`)
  - Confirm `git diff frontend/app/globals.css` is empty.
- [x] Report completion to owner and merge locally into `main` on owner approval.
