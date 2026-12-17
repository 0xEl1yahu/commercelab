# Customer accounts, sign-in, and role enforcement

**Status:** Approved by owner (17 December 2026).

---

## Intent

CommerceLab currently has staff authentication for `/admin` (Better Auth in `auth` schema, EdDSA JWTs verified by FastAPI) and guest-only checkout on the storefront. Because `auth."user"` has only ever held staff accounts, every layer currently equates "valid Better Auth session/JWT" with "admin".

This feature adds **customer accounts** (sign-up, sign-in, sign-out, order history under `/account`, and checkout prefill) while introducing **strict role separation** (`customer` vs `admin`) enforced independently across the database, Better Auth, Next.js middleware/server helpers, and FastAPI. Admins remain able to shop on the storefront using the same account.

---

## Goals

1. **Role separation across every boundary:**
   - Every user in `auth."user"` has a server-controlled `role` (`'customer'` or `'admin'`), defaulting to `'customer'`.
   - A customer can never self-assign or escalate to `'admin'` via Better Auth APIs.
   - Next.js (`proxy.ts`, Server Components, `/api/admin/*` relays) and FastAPI (`require_admin`) independently enforce `role === "admin"` for all admin screens, data, and mutations.
   - A valid customer JWT hitting FastAPI `/admin/*` receives **`403 Forbidden`** (distinct from unauthenticated `401`).
2. **Customer sign-up, sign-in, and sign-out:**
   - Customers register and sign in with **email + password** at `/sign-up` and `/sign-in`.
   - Staff continue to sign in with **username + password** at `/admin/sign-in`.
   - Browser code still never receives raw JWTs (`/token` stays disabled).
3. **Account-scoped customer rows and order history:**
   - Signed-in orders attach to a dedicated `public.customers` row keyed by `auth_user_id` (isolated from prior guest rows that happened to use the same email).
   - Signed-in users (both customers and admins) can view their own order history at `/account` and open each order's detail/aftercare page (`/orders/[token]`).
   - Guest checkout continues to work unchanged without an account.
4. **Checkout prefill:**
   - When signed in, `/checkout` pre-fills contact details (`name`, `email`, and last used `phone` if present on the customer's `public.customers` row) when no locked retry attempt is in `sessionStorage`, and forwards the session JWT so the order is linked to `auth_user_id`.
5. **Clean UX for cross-role navigation:**
   - A signed-in customer visiting `/admin` or `/admin/orders/[reference]` receives HTTP `403` with a clear "Staff access only" screen (never a redirect loop, never admin data).
   - A signed-in customer visiting `/admin/sign-in` is told they are signed in as a customer and offered sign-out or return to the shop (never redirected into `/admin`).

---

## Non-goals (this phase)

- **Claiming historical guest orders** by email or token. Only orders placed while signed in appear in `/account`. *(Owner)*
- **Saved delivery addresses** or address book management. *(Owner)*
- **Password change, password reset by email, email verification, or OAuth/social sign-in.** (House rule: no email delivery.) *(Owner)*
- **Multiple simultaneous sessions** (e.g., signed in as both customer and admin in the same browser profile). *(Owner)*
- **Granular staff permissions** beyond `customer` vs `admin`. *(Builder)*
- **Locking `/orders/[token]` behind login.** Guest orders still rely on `public_token`; signed-in orders remain reachable via their `public_token` link as well as from `/account`. *(Builder)*

---

## Anti-goals (a failure even if it works)

- **Any customer accessing `/admin`, `/api/admin/*`, or FastAPI `/admin/*`** — including by calling FastAPI directly with a valid customer JWT, or by hitting `/api/admin/events` (SSE) or `/api/admin/dashboard`.
- **Self-escalation via Better Auth:** passing `role: "admin"` in `POST /api/auth/sign-up/email` or `POST /api/auth/update-user` must be ignored or rejected, never persisted.
- **Unverified account hijacking guest orders:** signing up with an existing guest's email must never expose that guest's prior orders.
- **Re-running the additive migration promoting customers to admin.**
- **Breaking the schema/role boundary:** `commercelab_api` must still have zero access to `auth`, and `commercelab_auth` must still have zero access to `public`.
- **Exposing `unit_cost`, margin, or raw `available` stock** on any `/me/*` or public route.
- **Raw JWTs reaching the browser:** `/api/auth/token` and `set-auth-jwt` remain disabled.

---

## Approaches considered

1. **One Better Auth instance with a `role` column** *(Chosen — Owner)*:
   - Single `auth` schema, single session cookie, `role` column on `auth."user"` (`'customer' | 'admin'`).
   - Pros: zero extra auth infrastructure, admins naturally share the storefront and `/account`, simple JWT verification with one JWKS endpoint.
   - Trade-off accepted by owner: one active session per browser profile.
2. **Two separate Better Auth instances / cookie prefixes** *(Rejected — Owner)*:
   - Avoids accidental cross-use of sessions, but doubles auth config, JWKS endpoints, and session handling for little gain in a single-shop monolith.

---

## Data (PostgreSQL)

### 1. `auth."user"` (`commercelab_auth` schema)

Add a non-null `role` column with a named database-level `CHECK` constraint:

```sql
"role" text not null default 'customer' constraint user_role_valid check ("role" in ('customer', 'admin'))
```

- Update the comment in `commercelab/data/db.sql` above `CREATE SCHEMA auth` to note this project-added column/constraint.
- **`create-admin.ts`** sets `role = 'admin'` for newly created staff accounts (explicitly via `internalAdapter` or `pool.query('UPDATE "user" SET role = $1 WHERE id = $2', ['admin', user.id])` if `input: false` strips `role` from `createUser`, verified by unit test).
- **Idempotent additive migration (`commercelab/data/2026-12-17-customer-accounts.sql`):**
  - Gate the backfill strictly on the `role` column not yet existing inside a `DO $$ ... $$` block:
    1. If `auth."user".role` does not exist: `ALTER TABLE auth."user" ADD COLUMN "role" text;`, backfill `UPDATE auth."user" SET "role" = 'admin' WHERE "role" IS NULL;` (all pre-migration users are staff), then `ALTER TABLE auth."user" ALTER COLUMN "role" SET DEFAULT 'customer', ALTER COLUMN "role" SET NOT NULL;`.
    2. Ensure `CONSTRAINT user_role_valid CHECK ("role" IN ('customer', 'admin'))` exists.
  - Re-running the migration after customers have registered is a complete no-op and never touches existing customer rows.

### 2. `public.customers` (`commercelab_api` schema)

Add `auth_user_id TEXT` (nullable) and replace the single global email unique index with two partial unique indexes:

```sql
ALTER TABLE customers ADD COLUMN auth_user_id TEXT;

DROP INDEX customers_email_lower_idx;

-- Guest checkouts still deduplicate by case-insensitive email.
CREATE UNIQUE INDEX customers_guest_email_lower_idx
    ON customers (lower(email)) WHERE auth_user_id IS NULL;

-- Signed-in accounts get one isolated customer row keyed by Better Auth user id.
CREATE UNIQUE INDEX customers_auth_user_id_idx
    ON customers (auth_user_id) WHERE auth_user_id IS NOT NULL;
```

- **Why partial unique indexes:** If a guest ordered as `alice@example.com` (`auth_user_id IS NULL`) and later registers with `alice@example.com`, the signed-in account gets its own `customers` row (`auth_user_id = sub`) without violating uniqueness and without exposing the guest row's orders.
- **No cross-schema FK:** Preserves the strict `commercelab_api` / `commercelab_auth` isolation.
- **Grants:** Unchanged (`commercelab_api` owns DML on `public`; `commercelab_auth` owns DML on `auth`).
- **Schema preflight (`scripts/check_shop_schema.py`):** Check `public.customers.auth_user_id` and `auth.user.role` via **`pg_catalog.pg_attribute`** joined to `pg_class` and `pg_namespace` (`attnum > 0 AND NOT attisdropped`), rather than `information_schema.columns` (which hides `auth` columns from `commercelab_api`).

---

## Auth & JWT Contract

### Better Auth (`frontend/lib/auth-config.ts`)

- `emailAndPassword: { enabled: true }` (remove `disableSignUp: true`).
- `user.additionalFields`:
  ```ts
  role: {
    type: "string",
    required: false,
    defaultValue: "customer",
    input: false,    // clients can never set or change role
    returned: true,  // always included on getSession() and JWT payload builder
  }
  ```
- `disabledPaths`: keep `["/token", "/is-username-available"]`; remove `"/sign-in/email"` so customers can sign in by email. (`changeEmail` and `deleteUser` remain disabled by default.)
- `jwt()` plugin: configure `jwt.definePayload` to include `sub`, `role` (from `user.role`), and `email`. Keep `alg: "EdDSA"`, `expirationTime: "15m"`, `disableSettingJwtHeader: true`.
- `auth-client.ts`: remains same-origin `/api/auth/*`; `emailAndPassword` methods are built into `createAuthClient` alongside `usernameClient()`.

### FastAPI (`commercelab/api/admin_auth.py` — extended in place, no new module)

- Extend `AdminPrincipal` → `AuthPrincipal(user_id: str, role: Literal["customer", "admin"], expires_at: datetime)` (keep `AdminPrincipal = AuthPrincipal` alias if helpful for existing tests).
- `TokenVerifier.verify(token)`:
  - Continues enforcing `alg in ["EdDSA"]`, `kid`, `exp`, `iss`, `aud`, `sub`.
  - Requires `role` claim to be present and in `{"customer", "admin"}` (rejects missing/unknown role as `InvalidToken` → `401`).
- FastAPI dependencies (all in `commercelab/api/admin_auth.py`):
  - `require_auth` → returns `AuthPrincipal`; raises `401` if missing/invalid.
  - `optional_auth` → checks `if authorization is None: return None`; if an `Authorization` header *is* present (even empty or malformed), validates it and raises **`401`** on failure (never silently downgrades a broken auth header to guest).
  - `require_admin` → depends on `require_auth`; if `principal.role != "admin"`, raises **`403 Forbidden`** (`{"detail": "Admin access required"}`).
- Keep `Admin = Annotated[AuthPrincipal, Depends(require_admin)]`, and add `Authenticated = Annotated[AuthPrincipal, Depends(require_auth)]` and `OptionalAuth = Annotated[AuthPrincipal | None, Depends(optional_auth)]`.
- Document `403` on `/admin/*` routes and `401` on `POST /checkout` and `GET /me/orders` in FastAPI `responses={...}` so `openapi.json` stays accurate.

---

## Middleware & Next.js Server Boundary

### 1. Request interceptor (`frontend/proxy.ts` — Next.js 16 convention) *(Builder)*

- Matcher covers `/admin/:path*` and `/account/:path*`.
- Explicitly skips `/admin/sign-in` inside `proxy.ts`.
- Uses `getSessionCookie(request)` from `"better-auth/cookies"` (handles both plain and `__Secure-` cookie prefixes) for a lightweight early redirect of clearly unauthenticated navigations (`/admin/*` → `/admin/sign-in`, `/account/*` → `/sign-in?next=...`).
- Does **not** query the database or trust cookie presence for authorization — full session + role verification happens in Server Components, Route Handlers, and FastAPI.

### 2. Server-side auth helpers (`frontend/lib/admin-api.ts` — extended in place, no new `lib/` files)

- Enable `experimental: { authInterrupts: true }` in `frontend/next.config.ts` and add `frontend/app/admin/forbidden.tsx` so non-admin access to `/admin` and `/admin/orders/[reference]` returns a genuine HTTP **`403`** with a clean "Staff access only" UI. *(Builder)*
- Extend `frontend/lib/admin-api.ts` in place (avoiding a separate `session.ts` or `customer-api.ts`):
  - `getSession()` → wraps `getAuth().api.getSession({ headers: await headers() })`, returns typed session with `user.role: "customer" | "admin"` or `null`.
  - `requireAuthenticatedSession(nextPath?)` (for `/account`) → redirects to `/sign-in` if no session.
  - `requireAdminSession()` (for `/admin` and `/admin/orders/[reference]`):
    - No session → `redirect("/admin/sign-in")`.
    - `session.user.role !== "admin"` → calls `forbidden()` (HTTP `403`, never redirects to `/admin/sign-in`).
  - Merge `adminGet` and customer server fetches through one shared `bearerGet<T>(token, path, query)` helper, exposing `authenticatedGet<T>(path, query)` alongside `adminGet<T>(path, query)`.
- **Zero new Next.js `/api/*` route handlers:** `/account` and `/checkout` fetch FastAPI server-side; only existing routes are updated:
  - `/api/admin/*` route handlers (`dashboard`, `events`, `orders/*`, `requests/*`, `refunds/*`):
    - Ignore any client-supplied `Authorization` header.
    - Wrap session lookup in `try/catch` (returning `502` on auth DB failure).
    - If no session → `401`.
    - If `session.user.role !== "admin"` → **`403`** immediately **before** calling `getToken()`, so a customer session never mints an admin-bound JWT.
  - `/api/checkout/route.ts`:
    - Ignore any client-supplied `Authorization` header.
    - Check for a session credential (`getSessionCookie(request)`).
    - When a session cookie is present:
      - Enforce the same trusted-origin CSRF check as `relayAdminMutation`; if the origin is not allowed, return **`403`** (never strip the session and proceed as guest).
      - Mint the server-side JWT via `sessionToken(request.headers)` inside `try/catch` (auth DB error → `502 upstreamUnavailable`, preserving the client's retryable idempotency key).
      - If a valid token is returned, forward `Authorization: Bearer <jwt>` alongside `Idempotency-Key` to FastAPI `POST /checkout`. (If the cookie is stale/expired and `sessionToken` returns `null`, forward without `Authorization` as guest; retrying a locked signed-in `sessionStorage` attempt will cleanly return `409 IdempotencyConflict`.)
    - When no session cookie is present: forward without `Authorization` and without requiring an `Origin` header (preserves guest checkout and non-browser callers like `scripts/compose_smoke.sh`).

---

## Backend API & Domain (`commercelab/` — zero new Python modules)

### 1. `domain/customers.py`

- Extend the existing `find_or_create(conn, contact, *, auth_user_id: str | None = None)` in place (preserving all existing callers/tests):
  - When `auth_user_id is None` (guest): targets the partial unique index `ON CONFLICT ((lower(email))) WHERE auth_user_id IS NULL DO NOTHING RETURNING id`, then `SELECT id FROM customers WHERE lower(email) = lower(%s) AND auth_user_id IS NULL`.
  - When `auth_user_id is not None` (signed-in account): `INSERT INTO customers (name, email, phone, auth_user_id) VALUES (%s, %s, %s, %s) ON CONFLICT (auth_user_id) WHERE auth_user_id IS NOT NULL DO UPDATE SET name = EXCLUDED.name, email = EXCLUDED.email, phone = EXCLUDED.phone RETURNING id` (keeps the latest phone number available for next checkout's prefill; `order_addresses` still snapshots every order's delivery details).

### 2. `domain/orders.py` & `api/routes/orders.py`

- **Single new endpoint (`GET /me/orders`):** No separate `GET /me/profile` route or `AccountProfileOut` model.
- `POST /checkout`: takes `OptionalAuth`, passes `auth_user_id=principal.user_id if principal else None` into existing `orders.guest_checkout(...)` (no duplicate `account_checkout` function) and `request_hash(..., auth_user_id=auth_user_id)` (default `None`, keeping `scripts/seed.py` compatible) so an idempotency key cannot be replayed across different principals.
- `GET /me/orders` (requires `Authenticated`, query `limit` default 20 max 50, `offset` default 0):
  - Returns `AccountOrdersOut(phone: str | None, items: list[AccountOrderSummaryOut], total: int, limit: int, offset: int)` inside `read_snapshot(conn)`.
  - `phone` comes from the linked `customers` row (or `None` before the user's first order), so `/checkout` can prefill `phone` by calling `GET /me/orders?limit=1` (or `limit=0` — `limit` ge=0, le=50) without introducing a second `/me/profile` contract.
  - Each item includes `reference`, `token` (matching `CheckoutOut` and `CustomerOrderOut`), `status`, `payment_outcome` (via the shared helper used by `orders.get_order()`), `total`, `item_count` (`SUM(order_items.quantity)`), `created_at` (ordered by `created_at DESC, id DESC`). No `unit_cost`, no numeric `id`.
  - Returns `phone: None, items: [], total: 0` if the user has no linked `customers` row yet (never `404`).
  - `Cache-Control: no-store`.

*(Contract freeze: add only `AccountOrderSummaryOut` + `AccountOrdersOut` to `commercelab/api/models.py`, regenerate `openapi.json`, regenerate `frontend/lib/api-types.ts`.)*

---

## Frontend Screens & Flows (`frontend/`)

- **Styling freeze *(Owner)*:** `frontend/app/globals.css` is **frozen** for this feature — do not edit it. All new screens and components (`/sign-in`, `/sign-up`, `/account`, `/admin/forbidden.tsx`, header auth link) must reuse the existing design tokens and utility classes in `globals.css` (and pass `no-literal-colours` + `storefront-colours.test.ts`).

1. **Header (`components/shell/site-header.tsx`):**
   - Keep `SiteHeader` free of server-side `getSession()` calls so static content pages (`/contact`, `/terms`, `/privacy`, `/delivery-returns`) stay static, `/admin/*` does not trigger extra `auth` queries, and root layout rendering never crashes if the auth DB is down.
   - Add a small client auth-link slot (`authClient.useSession()`) inside the header's right-side controls (fitting within the existing ~170px horizontal budget at `xl` so the 52px header height invariant holds):
     - Signed out → "Sign in" link (`/sign-in`).
     - Signed in → "Account" link (`/account`).
   - Call `router.refresh()` on sign-in and sign-out transitions so server components update cleanly.
2. **`/sign-in` and `/sign-up`:**
   - Plain, confident copy matching the shop's tone (no mention of confirmation emails).
   - Email + password form (min 8 characters for customer sign-up; `create-admin` keeps 12).
   - Optional `?next=/checkout` safe relative redirect after sign-in/sign-up (reject protocol-relative or external URLs).
   - If already signed in, redirect to `/account` (or validated `next`).
3. **`/account`:**
   - Displays the signed-in user's name and email, a "Sign out" button (which also clears `commercelab.checkout-attempt.v1` from `sessionStorage` so a subsequent user in the same tab doesn't inherit a locked attempt), and an "Admin dashboard" link when `session.user.role === "admin"`.
   - Lists the user's orders (reference, date, status, item count, total, link to `/orders/[token]`), with a clean empty state ("You haven't placed any orders yet" + link to shop).
4. **`/checkout`:**
   - Works for guests as today (with an optional subtle "Have an account? Sign in" link returning to `/checkout`).
   - When signed in, server-fetches `GET /me/orders?limit=0` (falling back to `phone = ""` if the backend call fails) and passes `initialContact` (`name`, `email`, `phone`) into `CheckoutForm`.
   - Prefill applies **only** to initial form state when no `uncertainAttempt` is restored from `sessionStorage`, and never overwrites user edits or a locked retry body.
5. **`/admin`, `/admin/orders/[reference]`, & `/admin/sign-in`:**
   - Unauthenticated `/admin` → redirect to `/admin/sign-in`.
   - Customer on `/admin` or `/admin/orders/[reference]` → HTTP `403` via `forbidden()` rendering `app/admin/forbidden.tsx` ("Staff access only" + link to `/` + sign-out button).
   - Customer on `/admin/sign-in` → clear notice that they are signed in with a customer account, with a sign-out button to switch to staff sign-in (never redirects to `/admin`).

---

## Testing & Verification

- **Backend unit & API tests (`pytest`):**
  - Schema & migration tests (`tests/data/test_schema.py`, `tests/data/test_roles.py`):
    - `auth."user".role` CHECK constraint and `'customer'` default.
    - `2026-12-17-customer-accounts.sql` idempotency: running twice with both pre-existing staff and newly created customer rows leaves staff as `'admin'` and customers as `'customer'`.
    - `customers` partial unique indexes (same email allowed once as guest + once as account; two guests with same email rejected; two rows with same `auth_user_id` rejected).
    - Role isolation: `commercelab_auth` cannot read `public.customers.auth_user_id`; `commercelab_api` cannot read `auth."user".role`, while `check_shop_schema.py` still passes as `commercelab_api`.
  - Auth & security tests (`tests/api/test_admin_auth.py` / `tests/api/test_admin_routes.py`) *(Owner)*:
    - **Token injection & forgery:** reject unsigned (`alg: "none"`), symmetric-downgrade (`HS256`), tampered-payload, attacker-signed (`role: "admin"` with unknown/wrong key), expired, wrong-`iss`/wrong-`aud`, and role-less JWTs with **`401`** on both `/admin/*` and `/me/orders`.
    - **Unauthorized user querying every admin route:** assert a valid **customer** JWT gets **`403`** (and never leaks `unit_cost`, margin, or raw stock) across **every** FastAPI `/admin/*` endpoint (`GET /admin/dashboard`, `GET /admin/events`, `GET /admin/orders/{ref}`, `POST /admin/orders/{ref}/fulfil`, `POST /admin/orders/{ref}/cancel`, `POST /admin/requests/{id}/approve`, `POST /admin/requests/{id}/decline`, `POST /admin/refunds/{id}/retry`) — **mutation-checked** by confirming removing the role check breaks the suite.
    - **Checkout auth header safety:** malformed, forged, or empty `Authorization` header on `POST /checkout` → **`401`** (never silently falls back to guest).
    - Both valid customer and admin JWTs are accepted on `GET /me/orders` and `POST /checkout`.
  - Domain tests (`tests/domain/test_customers.py`, `test_orders.py`):
    - Concurrent `find_or_create_for_account` race test.
    - Guest order + subsequent account sign-up with same email: `/me/orders` returns 0 orders until the account places an order.
    - `assert_all_hold` after authenticated checkout.
- **Frontend unit tests (`vitest`):**
  - Role guard & token-injection tests for `requireAdminSession`, every `/api/admin/*` relay (`401` unauthenticated, `403` customer, `502` auth DB error, **and** ignoring any client-injected `Authorization: Bearer ...` header on the incoming request), `/api/checkout` (forwards server-minted JWT + enforces origin when signed in, ignores client-supplied `Authorization` header, allows guest without origin), `create-admin` setting `role = 'admin'`, and safe `next` redirect validation.
- **Playwright E2E (`frontend/e2e/accounts.spec.ts`):**
  - Reuse `storageState` where practical to respect Better Auth's rate limit (`3 / 10 s`).
  - **Wrong-password & privilege-escalation checks *(Owner)*:**
    - Customer sign-in with wrong password (and non-existent email) fails cleanly with a generic error and sets no session cookie.
    - Staff sign-in with wrong password fails cleanly and sets no session cookie.
    - Direct `POST /api/auth/sign-up/email` with `role: "admin"` in the JSON body (and `POST /api/auth/update-user` attempting `role: "admin"`) still yields `role === "customer"` and is blocked from `/admin`.
    - Client-injected `Authorization: Bearer <forged>` header sent to `/api/admin/dashboard` or `/api/admin/events` without an admin session is rejected (`401`/`403`).
  - Customer sign-up → checkout (prefilled) → order appears in `/account` → opens `/orders/[token]`.
  - Prior guest order with same email does **not** appear in `/account`.
  - Signed-in customer attempting `/admin`, `/admin/sign-in`, `/api/admin/dashboard`, `/api/admin/events`, and an admin mutation relay (`/api/admin/orders/...`) is blocked (`403` / forbidden UI, no redirect loop).
  - Signed-in admin can access `/admin`, place an order on the storefront, and see that order in `/account`.
- **Screenshots:** Desktop only (no phone screenshots).
