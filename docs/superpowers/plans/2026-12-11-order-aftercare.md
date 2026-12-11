# Order Aftercare Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal**

Let customers request and undo aftercare, let staff decide requests and send or cancel orders, and make approved refunds converge after retries and restarts.

**Architecture**

Keep PostgreSQL as the shop record and add one table, `order_requests`. Extend the existing order, payment, refund and stock paths. FastAPI owns eligibility and money, while Next.js relays authenticated staff commands and renders separate checkout, customer order and staff order projections.

**Tech stack**

PostgreSQL 17, psycopg, FastAPI, Pydantic, pytest, Next.js, Better Auth, Vitest and Playwright.

**Spec**

[Order aftercare design](../specs/2026-12-11-order-aftercare-design.md)

## Global constraints

- A paid unsent order is eligible for cancellation. A sent order is eligible for refund requests. This resolves the draft's conflicting eligibility rules and is a builder proposal for owner approval.
- The customer uses the order link and staff use the current Better Auth session and API JWT. Authentication, roles and the staff-only cost boundary stay in the existing layers.
- Money is an exact-penny `Decimal` in Python and a decimal string on the wire. Accept a finite positive amount with at most two decimal places. Use the stored amount for provider calls.
- Hold no application transaction across a provider call. Domain write transactions acquire locks in this order when needed: order, payment, request, refund, then stock rows by ascending product ID. Acquire the parent lock in a separate statement before checking child rows. Sample `clock_timestamp()` after the relevant locks for time-gated actions. Tests inject `as_of`.
- `CANCEL_UNDO_MINUTES` defaults to 30. Persist the deadline on creation. Undo requires `t < undo_until` and admin decision requires `t >= undo_until`.
- Reuse the current seed, analytics, activity trigger, auth and routing patterns. The one-time additive SQL upgrade is applied explicitly by the database owner. Existing native and Compose shop records and auth data travel through the upgrade.
- Test first and use a fresh reviewer for each task. Use the strongest available reviewer for auth, cancellation and refund correctness. Any commit, push, database rollout or merge follows owner authorization.

## Review focus

| Failure or boundary | Owning test |
|---|---|
| A refund call completed or never began before the API process stopped | `test_cli_resumes_committed_refund_after_restart` |
| A stale retry is submitted after another attempt fails again | `test_retry_expected_attempt_is_single_use` |
| An expired order is charged and the response is lost | `test_reconcile_recovers_late_charge_after_lost_response` |
| A withdrawal waits on a row lock across the deadline | `test_withdraw_waiting_across_deadline_conflicts` |
| Checkout replay would expose aftercare fields or report a successful charge as a decline | `test_checkout_replay_keeps_aftercare_private_and_reports_charge` |

## File map

| Area | Modify or reuse | Create |
|---|---|---|
| Schema, upgrade, seed | `commercelab/data/db.sql`, `scripts/check_shop_schema.py`, `scripts/seed.py`, `commercelab/config.py`, `compose.yaml`, `.env.example` | `commercelab/data/2026-12-11-order-aftercare.sql` |
| Lifecycle, provider and stock | `commercelab/domain/orders.py`, `payments.py`, `inventory.py`, `commercelab/api/dependencies.py`, `scripts/reconcile.py` | `commercelab/domain/requests.py` |
| HTTP and analytics | `commercelab/api/models.py`, `errors.py`, `routes/orders.py`, `routes/admin.py`, `commercelab/analytics/load.py`, `metrics.py`, `dashboard.py`, `openapi.json` | Use the existing routers and analytics modules |
| Customer web | `frontend/app/orders/[token]/page.tsx`, `frontend/lib/checkout-outcome.ts`, `frontend/components/checkout/checkout-form.tsx`, `frontend/lib/proxy.ts`, `types.ts`, `api-types.ts` | `frontend/components/checkout/order-aftercare.tsx` and the two customer mutation route handlers |
| Staff web | `frontend/lib/admin-api.ts` and `auth.ts`, `frontend/components/admin/dashboard.tsx`, `admin-header.tsx`, `live-orders.tsx`, `payments-card.tsx` | `frontend/app/admin/orders/[reference]/page.tsx`, `frontend/components/admin/order-actions.tsx`, `requests-panel.tsx` and the five staff mutation handlers |
| Verification | Existing test files named per task, `frontend/e2e/checkout.spec.ts` and `admin.spec.ts`, `README.md`, `docs/architecture.md` | `tests/domain/test_order_requests.py`, `tests/domain/test_refunds.py`, `frontend/e2e/aftercare.spec.ts` |

## Freeze the schema and HTTP contract

**Files and interfaces**

- Extend `orders` with `fulfilled_at`, `fulfilled_by` and `cancelled_at`. New transitions set their event timestamps. An existing fulfilled order can have an unknown send date. Backfill cancellation time only where a final failed payment supplies the historical cancellation time.
- Add `order_requests` as specified, with unique `(order_id, client_key)`, one open row per order, checks on kind/status and terminal timestamp, and an index on `(order_id, id DESC)` for history. A refund reason is required and trimmed to 1–1000 characters. Cancellation reason is optional and subject to the same limit when present. Notes are trimmed, optional and at most 500 characters.
- Extend `refunds` in place with `unknown`, `request_id UNIQUE`, `source`, `created_by`, `updated_at`, `provider_reference UNIQUE` and `attempt_no >= 1`. Link `request_id` exactly for `source='request'` and take the actor from the request. For `admin_cancel` require `created_by`. Allow one `admin_cancel` or `late_charge` refund per payment through a partial unique index. Preserve existing refund rows and reasons under `historical`. Use explicit sources on new writes. Count every obligation once against the cap, regardless of attempt status.
- Add nullable `payments.simulated_charge_outcome` with the two definitive outcomes. It is a demo receipt visible before and across lifecycle settlement. Persist it independently of `payments.status` so recovery can tell whether the simulator actually accepted an attempt. All provider data stays in PostgreSQL.
- Use `CheckoutOut` for checkout, `CustomerOrderOut` for the token route and `AdminOrderOut` for staff. Reuse the base order and line fields where their meaning agrees. Customer reads carry `payment_outcome`, event timestamps, `refunded_total`, `refunds`, `requests` and `actions`. Customer requests include `id`, kind, status, reason, timestamps, note, `can_withdraw`, and the linked `CustomerRefundOut | null`. Customer refunds include ID, amount, status and timestamps. Staff reads add staff actors, charge and refund balance, `attempt_no`, source and command availability. Staff responses omit the bearer order token. Return the newest 20 rows per history plus any open request or unresolved refund and its linked request. Mark each truncated history with `has_more_requests` or `has_more_refunds`.
- Use `PaymentOutcome = pending | paid | declined | unconfirmed | cancelled_after_payment` for both public projections. A definite decline requires a provider response, while an expired checkout without a confirmed charge is unconfirmed. Only the checkout outcome drives retry or navigation. Checkout carries its existing order fields and the new outcome field.
- Specify `CustomerActions{can_request_cancel,can_request_refund}` and `AdminActions{can_fulfil,can_cancel}` in the order reads. Staff request summaries carry `can_approve` and `can_decline`. Staff refund summaries carry `can_retry` and `attempt_no`. Include the stored deadline and window length in the customer contract to render the countdown and submission copy.
- Use `ConflictOut{code,detail}` for `409`. Codes are `order_state`, `request_open`, `request_changed`, `undo_window_closed`, `cooling_off`, `request_decided`, `idempotency_conflict`, `refund_in_progress`, `refund_balance_changed`, and `refund_attempt_changed`. Malformed input or an amount inappropriate for the request kind returns `422`. Missing or mismatched order/request/refund scope returns `404`. Staff routes declare `Admin` first.

| Route | Result and replay |
|---|---|
| `POST /checkout` | `CheckoutOut`, existing 201 create / 200 replay |
| `GET /orders/{token}` | `CustomerOrderOut` |
| `POST /orders/{token}/requests` | `CustomerRequestOut`, 201 create / 200 replay with same UUID `Idempotency-Key` and normalized body |
| `POST /orders/{token}/requests/{id}/withdraw` | `CustomerRequestOut`, 200 including when already withdrawn |
| `GET /admin/orders/{reference}` | `AdminOrderOut`. Parse a canonical `CL-` reference using the existing formatter's minimum width of five digits |
| `POST /admin/orders/{reference}/fulfil` | `AdminOrderOut`, 200 including when already fulfilled |
| `POST /admin/orders/{reference}/cancel` | `AdminRefundOut`, 200 after dispatch. `{note?, expected_request_id?}` must match the current open cancellation request, with omitted/null meaning none |
| `POST /admin/requests/{id}/approve` | `AdminRefundOut`, 200 after dispatch. `{amount?, note?}` requires amount for refund requests and absence of amount for cancellations |
| `POST /admin/requests/{id}/decline` | `AdminRequestOut`, 200 with `{note?}` |
| `POST /admin/refunds/{id}/retry` | `AdminRefundOut` with the latest attempt and provider status, 200 with `{expected_attempt}` |
| `GET /admin/dashboard` | `DashboardOut` adds `requests` with `open_requests`, `unresolved_refunds` and `recent_automatic_refunds`. Commands that already changed state return a typed conflict unless an explicit 200 replay is listed above |

- [ ] Add red tests to `tests/data/test_schema.py`, `tests/data/test_roles.py`, `tests/data/test_activity_notify.py` and `tests/scripts/test_check_shop_schema.py`. Assert the new constraints reject duplicate open requests and duplicate linked refunds, the new table notifies, API role can write it, and auth role cannot read it. Add an upgrade check against a clone of the pre-change schema with existing shop/auth rows, proving preserved IDs, reasons, tokens, row counts and stock.
- [ ] Run `uv run pytest -q tests/data tests/scripts/test_check_shop_schema.py tests/api/test_openapi_export.py`. Observe the new assertions fail on the old schema and models.
- [ ] Update fresh DDL, upgrade DDL and schema preflight together. Apply the upgrade twice to the disposable clone. The second run should leave the schema and rows unchanged. Preserve truly unknown legacy dates as null. Update destructive reset drop order and seed insert/truncate order for the new foreign keys. Add deterministic seed timestamps, explicit historical origin and approved/open/declined request, after-payment cancellation, late-charge and failed-refund fixtures. Pass the new setting through Compose and `.env.example`.
- [ ] Add Pydantic models and declare routes with their dependencies, response models and status responses. Preserve the existing checkout and order-read handlers while connecting each new handler in the HTTP task. Export with `uv run python -m scripts.export_openapi` and `cd frontend && npm run gen:api`. Freeze those files before web implementation. Run the previous command plus `uv run pytest -q tests/scripts/test_seed.py tests/scripts/test_reset_db.py`. Review schema, data preservation and the generated contract.

## Implement order and request transitions

**Files and interfaces**

- `domain/requests.py` defines `create(conn, *, token: str, client_key: UUID, kind: RequestKind, reason: str | None, as_of: datetime | None = None) -> RequestRecord`, `withdraw(conn, *, token: str, request_id: int, as_of: datetime | None = None) -> RequestRecord` and `decline(conn, *, request_id: int, admin_id: str, note: str | None, as_of: datetime | None = None) -> RequestRecord`. It also defines `lock_for_decision(conn, *, order_id: int, request_id: int, as_of: datetime | None) -> RequestRecord`, `record_approval(conn, *, request_id: int, admin_id: str, note: str | None, decided_at: datetime) -> RequestRecord` and `allowed_actions(conn, *, order_id: int, as_of: datetime | None = None) -> CustomerActions`. Records carry IDs, kind, normalized values, status and decision/deadline timestamps. Domain types live in the domain modules.
- `orders.py` adds `fulfil(conn, *, order_id: int, admin_id: str) -> None` and `order_id_by_reference(reference: str) -> int`. Public token lookup stays order-scoped. Staff order lookup verifies the parsed ID in PostgreSQL.
- `inventory.py` adds `return_to_stock(conn, order_id: int) -> None`. Walk committed reservation or sale quantities by product ID, update `inventory.on_hand` and create an order-linked `return` movement per original sale. The order transition gates this operation.

- [ ] Add red `tests/domain/test_order_requests.py` cases for paid vs sent eligibility, same key after closure, wrong order token, deadline equality, terminal decisions, and `test_withdraw_waiting_across_deadline_conflicts`. Force the lock wait through `pg_stat_activity`, then cause the deadline to pass while the lock is held. Cover both request-vs-fulfil interleavings in `tests/domain/test_orders.py` and sale reversal in `tests/domain/test_inventory.py`.
- [ ] Run `uv run pytest -q tests/domain/test_order_requests.py tests/domain/test_orders.py tests/domain/test_inventory.py`. Observe the missing lifecycle behavior in the new cases.
- [ ] Implement parent-first locks, then state and deadline checks. Share the request predicates between commands and projected actions. Keep `reserved` and committed reservations unchanged on paid cancellation, and leave stock unchanged when settling late charges. Change `tests/support/invariants.py` to test order/product reversal quantities and give pre-payment cancellations their own stock rule. Exercise the balance invariant after all writes in domain tests.
- [ ] Run the same test command. Mutation-check the window and order-state guards. Review before extending the money paths.

## Implement refunds and late-charge recovery

**Files and interfaces**

- `payments.py` extends `PaymentProvider` with `refund(*, charge_reference: str, idempotency_key: str, amount: Decimal) -> RefundOutcome`. `RefundOutcome` contains a definitive status and provider reference. Extend the existing scripted fake. Bind the demo provider to the autocommit request or CLI connection, with the same settings in both entry points. A simulator charge stores its definitive receipt once atomically, with a deterministic reference derived from the charge key. Lookup reads that receipt and a previously settled provider reference where available.
- `payments.py` adds `create_pending_refund(conn, *, payment_id: int, amount: Decimal, source: RefundSource, request_id: int | None = None, created_by: str | None = None, reason: str | None = None) -> RefundRecord`, `dispatch_refund(conn, provider, *, refund_id: int, expected_attempt: int) -> RefundRecord` and `retry_refund(conn, provider, *, refund_id: int, expected_attempt: int) -> RefundRecord`. `RefundRecord` includes its stable ID, payment ID, amount, origin, status, provider reference, attempt number and timestamps. Creation is called inside the locked lifecycle transaction. For a linked request, resolve its successful payment by joining through the request's order and require approval in the same transaction. Dispatch loads the committed attempt by ID and version, calls the provider using the stored amount and charge reference, then settles via a status-and-attempt-checked update. A retry advances only the supplied failed attempt, clears the previous attempt reference and dispatches after commit.
- `orders.py` adds `cancel_paid(conn, provider, *, order_id: int, admin_id: str, note: str | None, expected_request_id: int | None, as_of: datetime | None = None) -> RefundRecord` and `approve_request(conn, provider, *, request_id: int, admin_id: str, amount: Decimal | None, note: str | None, as_of: datetime | None = None) -> RefundRecord`. The cancellation action and cancellation request approval share one internal transaction path. Creation of the obligation, order status and stock reversal commit together.
- Preserve `orders.reconcile()` and its order result shape. Add `payments.reconcile_refunds(conn, provider) -> dict[int, RefundStatus]` for the CLI and `payments.refund_candidates(conn) -> list[RefundRecord]` for dry-run. Dry-run counts pending charges, known late-success receipts and pending/unknown refunds without dispatching.

- [ ] Add red tests to `tests/domain/test_refunds.py`, `tests/domain/test_reconcile.py` and `tests/api/test_dependencies.py`. In `test_retry_expected_attempt_is_single_use`, drive £20 against £100 and force duplicate submission of the same attempt number, including after the next attempt fails. Assert one obligation, one key per attempt and no balance change on retry. Test a sub-penny amount, full cancellation, concurrent approve/retry, no open transaction at provider entry, timeout to unknown, and stale responses from an older attempt.
- [ ] Test `test_cli_resumes_committed_refund_after_restart` both before dispatch and after a lost response. In `test_reconcile_recovers_late_charge_after_lost_response` pause a checkout after observing the open payment, allow expiry and cancellation, then let the demo adapter store success and have a wrapper lose the response. A separate connection and adapter must discover it. Assert one recorded charge, one full refund obligation, unchanged cancellation timestamp and stock, and safe repeated reconciliation.
- [ ] Run `uv run pytest -q tests/domain/test_refunds.py tests/domain/test_reconcile.py tests/api/test_dependencies.py` and see the new cases fail.
- [ ] Implement the refund writer, optimistic attempt update and shared dispatcher. Reconcile refunds by resuming already authorized keys. Rework charge settlement to lock order then payment. Expiry rechecks for a durable result under the locks. If the simulator records success after expiry, include that cancelled/failed payment in recovery candidates. Upgrade the payment row and insert the late-charge refund in the same transaction. Settle the refund after the transaction commits. All paths preserve the original cancellation time and use the same cap check.
- [ ] Run the same command and `uv run pytest -q tests/domain/test_orders.py tests/scripts/test_seed.py`. Mutation-check the cap, attempt guard, unknown outcome handling and late-charge recovery. Review these tests and the full money-path diff with the strongest reviewer.

## Wire HTTP reads, commands and the staff feed

**Files and interfaces**

- `orders.py` adds `get_customer_order(conn, token: str) -> dict` and `get_admin_order(conn, reference: str) -> dict`. Use one PostgreSQL snapshot for order, linked request and refund status. Reuse the dashboard snapshot pattern for autocommit reads. The public projection filters to customer fields and derives refunds succeeded, order outcome and allowed actions. Staff can read actor IDs for username resolution in Next.js.
- `routes/orders.py` and `routes/admin.py` wire the frozen command responses to the domain interfaces. `errors.py` maps domain failures to the frozen status and code. The route handler obtains the admin principal and forwards its user ID. Next.js has no shop write access.
- `analytics/load.py` adds `load_aftercare(conn)` and `load_refunds_for_orders(conn, order_ids: list[int], as_of: datetime)`. Feed staff summaries contain order reference, customer display name/number, request/refund IDs and state, amount where it exists, and `undo_until`. Amount on an open partial refund request is null until staff choose it. Show open and unresolved records irrespective of analytics filters. Include the ten most recent automatic refunds and deduplicate across feed sections. Join customer number to the shop row and use the order's snapshot name when present. Keep refund share scoped to the selected counted order cohort, category allocation and successful settlement as of the snapshot.

- [ ] Add red cases in `tests/api/test_order_routes.py` and `test_admin_routes.py` for the frozen route table, all 401s, token ownership, malformed/inappropriate amounts, and `test_checkout_replay_keeps_aftercare_private_and_reports_charge`. Verify a stale request ID cannot approve another request through direct cancellation. Add red analytics tests in `tests/analytics/test_dashboard.py`, `test_load.py` and `test_metrics.py` for a prior-month refund, cancelled cohort membership, live notification, and open/unresolved feed visibility.
- [ ] Run `uv run pytest -q tests/api/test_order_routes.py tests/api/test_admin_routes.py tests/analytics` and confirm the new assertions fail with unwired handlers or old metrics.
- [ ] Implement the projections, domain calls, error mapping and analytics reads. Resolve the dashboard on the existing activity version and cache. Readiness depends on time, so the wire contract carries the deadline and the UI can tick its label without waiting for an SSE event. The mutation rechecks eligibility.
- [ ] Run the same tests plus `uv run pytest -q tests/api/test_openapi_export.py`. Compare the export to the frozen contract. Review public field boundaries and all staff mutations before web work.

## Build customer and staff web flows

**Files and interfaces**

- Use the generated `CheckoutOut`, `CustomerOrderOut`, `AdminOrderOut` and command response types. Update checkout replay and pending recheck behavior to use `payment_outcome`. Paid and cancelled-after-payment orders lead to the order link. Unconfirmed expiry preserves the link and avoids decline copy. Only a definite decline uses the decline copy.
- Create the two explicit Next.js POST route handlers `app/api/orders/[token]/requests/route.ts` and `app/api/orders/[token]/requests/[id]/withdraw/route.ts`. Pass the idempotency key through and preserve typed backend errors. The order page renders opening, undo, decision note and linked refund outcome. Use the returned deadline for a display countdown and refresh after the mutation.
- Add a typed helper in `frontend/lib/admin-api.ts` that accepts a fixed API path and the current request headers, obtains the session JWT and returns the backend status/body with `no-store`. Wire `app/api/admin/orders/[reference]/fulfil/route.ts`, `orders/[reference]/cancel/route.ts`, `requests/[id]/approve/route.ts`, `requests/[id]/decline/route.ts` and `refunds/[id]/retry/route.ts` under that same admin prefix. Check the same-origin mutation request at the cookie-authenticated Next route boundary, and pass the exact command body to FastAPI. Keep Better Auth account lookup in Next.js through its auth-only connection. Batch username resolution for the actor IDs on the staff page.
- Add the order detail with each permitted command, reason and note fields, current refundable balance and latest attempt version. Build the existing layout A dashboard panel, link latest-order rows and add exact-reference Find order in the header. Keep refund needs-attention and completed copy tied to the settled state. Read `frontend/AGENTS.md` and the installed Next.js route-handler guide before implementing.

- [ ] Extend `frontend/lib/checkout-outcome.test.ts` and `admin-relays.test.ts`. Assert the remaining checkout outcomes, session/JWT handling, same-origin mutation checks, `no-store` and forwarding of `404/409/422`. Add unit coverage to `frontend/lib/checkout-recheck.test.ts` for cancelled-after-payment and unconfirmed responses. Add red Playwright journeys in `frontend/e2e/aftercare.spec.ts`, reusing sign-in and order helpers.
- [ ] From `frontend/` run `npm test` and `npm run e2e -- --project=default e2e/aftercare.spec.ts` against the disposable e2e database. Confirm the new cases fail on the existing web UI.
- [ ] Build the flows and relay handlers. The browser formats times and money and renders API permissions. For Playwright, shift the specific request's creation time and deadline together into the past in the disposable e2e DB, then reload before approval. Verify create, replay, undo, waiting, approval and stock return through the UI and APIs. Cover a second order marked sent with a partial refund. Exercise staff retry from a seeded failed refund. Capture customer and admin states on desktop and phone in `docs/reviews/` with new aftercare-specific filenames.
- [ ] Run `npm test`, `npm run lint`, `npm run typecheck`, and the targeted Playwright command. Review at customer, admin and phone widths.

## Qualify the branch and rehearse the upgrade

- [ ] Update `README.md` and `docs/architecture.md` with the schema upgrade, recovery command and dry-run output, route boundaries, persistent demo charge receipt, and refund metrics. Run the upgrade with app writers stopped as the database owner using `psql -X -v ON_ERROR_STOP=1 -f commercelab/data/2026-12-11-order-aftercare.sql` against the explicitly selected database. Document backup and restore verification, and the option to restore the pre-upgrade copy if the cutover fails. Keep reset/reseed instructions for disposable shops.
- [ ] Rehearse a fresh reset and the one-time upgrade against separate disposable databases. Compare shop/auth counts and order tokens, schema preflight, role grants, stock and order invariants. Exercise API, web, staff login and refund recovery across process restart on the upgraded copy.
- [ ] Run `uv run ruff check .` and `uv run pytest -q` from the repository root. From `frontend/` run `npm test`, `npm run lint`, `npm run typecheck` and `npm run e2e` with an isolated `E2E_DATABASE_URL` and free ports. Record failing or skipped gates explicitly and attach the visual checks.
- [ ] Review the finished branch against the spec and contract. Apply the persistent shop upgrade and merge only at their owner-approved gates.

## Implementation verification

- Backend on isolated PostgreSQL 17 — 572 tests passed, including upgrade preservation, lock interleavings and restart recovery. Separate mutation checks caught changes that disabled the refund cap, attempt check, undo deadline, unknown outcome and late-charge handling.
- Frontend — 179 Vitest checks and 110 Playwright checks passed. Lint, the production build, generated contract stability and TypeScript passed. A follow-up browser run covered the expanded aftercare states and produced paired desktop and phone screenshots in `docs/reviews/`.
- Upgrade rehearsal — restored a populated pre-aftercare database, upgraded it twice, and compared shop and auth records. Verified 2,641 retained orders, 93 historical refunds, inventory, order links and staff credentials. Signed in with the retained account and recovered an interrupted refund on the upgraded copy.
- Compose verification — both images built. The API rejected the restored pre-upgrade schema, then started after the additive upgrade. The preserved staff account could sign in, review customer requests and approve a cancellation that restored stock. After all three containers were recreated, the packaged reconciliation CLI settled one interrupted refund and found zero candidates on the next run. The staff session and both test order links survived recreation.
- Repository Compose smoke — empty-schema startup was blocked. Transfer, checkout, stock changes and media bytes passed the container-recreation checks.
- Persistent shop upgrade — the configured native database at `localhost:5432/commercelab` was upgraded in a guarded transaction after restoring and rehearsing its pre-upgrade backup. Existing record fingerprints matched across the backup, its restored copy and the upgraded shop, including 2,540 orders, 96 historical refunds, 126 images and one staff account. The API role passed startup, existing order and refund reads, and the staff authorization check. Docker Desktop had no attached shop volume.
- Final branch review — checked the migration, access boundary, payment and stock invariants, and the staff and customer flows. The resulting staff-page fixes show the cooling-off progress, the amount on the approval button, and the approving staff member on request-backed refunds. Approver details are confined to the staff response.
