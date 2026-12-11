# Order aftercare: cancellations, refunds and sending orders

11 December 2026 · Draft for owner approval · Branch `aftercare`

Decisions are marked **Owner** (decided by the owner in the brainstorm) or
**Builder** (proposed by the builder; the owner can overturn any of them).
Mockups: `.superpowers/brainstorm/28546-1797019795/content/aftercare-v4.html`
(not committed; screenshots go in `docs/reviews/` when the UI is built).
Implementation: [Order aftercare implementation plan](../plans/2026-12-11-order-aftercare.md).

## Intent

Today an order's life ends at payment. Nothing marks it as sent, nothing
cancels a paid order, and nothing refunds one: the `refunds` table exists, but
only the seed writes to it. Worse, one race can take a customer's money and
throw the record away (see "The reconciliation race").

This phase gives every order a believable life after checkout:

- the customer can **ask** to cancel an order before it's sent, or **ask** for a
  refund afterwards, from the order page they already have;
- the customer gets a **cooling-off window** to undo that request;
- a signed-in admin **decides**: approves (choosing the refund amount) or
  declines, optionally with a note the customer sees;
- an admin can **mark an order sent** and **cancel** a paid, unsent order;
- the order page is where the customer **sees the answer**, because the shop
  sends no email.

It is the same project rule as before: it works on fake data and looks real,
and the money, stock and order rules are exactly right.

## Goals

1. A customer can request cancellation of a paid, unsent order, and a refund of
   a sent order, from `/orders/{token}`. **Builder clarification for owner approval**
2. A refund request carries a free-text reason; a cancellation request needs
   none. **Owner** (reason), **Builder** (none for cancellation)
3. Each request is stored in PostgreSQL with its own id and the database's
   timestamp, never the browser's. **Owner**
4. The staff queue is admin-only. The order link gives access to that order's
   own requests and outcomes. **Builder clarification for owner approval**
5. After a request is sent, the customer can undo it for `CANCEL_UNDO_MINUTES`
   (default 30). The order page shows the deadline and the time left. Admins
   see the deadline too and cannot decide until it passes. **Owner** (window
   and UI), **Builder** (length, a setting)
6. The admin approves or declines. On approving a refund the admin chooses the
   amount, from £0.01 to what is left to refund. Approving a cancellation
   refunds the full amount left. **Owner**
7. The answer, and the admin's note if any, appears on the customer's order
   page. **Owner**
8. An admin can mark a paid order as sent, and cancel a paid, unsent order
   (full refund, stock back on sale). Only admins can cancel. **Owner**
9. The reconciliation race is closed: a charge that lands on a cancelled order
   is recorded and refunded in full automatically. **Builder**
10. The dashboard's live updates cover requests, as they already cover orders,
    payments, refunds and stock.

## Non-goals (this phase)

- Email or any notification outside the order page. (House rule: copy promises
  only what the system does.)
- Customer accounts or a list of a customer's orders. The order link is the key.
- Proving that a request came from the customer, beyond holding the order link
  (that would need accounts or an emailed code).
- Live updates on the customer's order page. It shows the answer on reload. **Builder**
- Item-level returns: the customer doesn't choose lines, and approving a refund
  doesn't put stock back. Restocking returned goods is a later admin action
  (the `'return'` stock movement already exists). **Owner** (amount, not lines),
  **Builder** (no restock on refund)
- Admin cancellation of a **pending** order (awaiting payment). Reconciliation
  owns those; a second path would reopen the race. **Builder**
- Partial cancellation (cancelling some lines).
- An admin list of orders to send (layout B). The owner chose layout A.
- Scheduling `reconcile.py`. It stays manual (or cron).
- A real payment provider.

## Anti-goals (a failure even if it works)

- More refunded than was charged, on any payment, ever, including under races.
- A refund recorded as `failed` because the provider timed out. A timeout is
  `unknown`, exactly as for charges.
- A provider call made with a database transaction open.
- An undo accepted after the window, or an admin decision accepted before it.
- An order marked sent while a cancellation request is open, or cancelled
  after it was sent.
- A customer told "You weren't charged" when they were.
- Request reasons, admin notes or refund details reaching any unauthenticated
  route other than the order's own token route.
- Any of this computed in the browser. The page renders what the API says,
  including what the customer may do next.

## Approaches considered

**Where the admin side lives** (the owner's pick, from the mockups):

| | Approach | Trade-off |
|---|---|---|
| **A** ✔ | **A Requests panel on the dashboard**; each row opens an admin order page holding every action | Least new frontend; requests are where staff already look and are live already. No list of orders waiting to be sent |
| B | An Orders section: tabs for "Needs action", "To send", "All", plus the order page | One place for requests and sending; two new pages. The builder's pick, not chosen |
| C | A drawer over the dashboard, no new pages | No pages at all, but cramped, and no link to an order |

**Owner: A.** To make sending reachable without B's list, the admin header
gets a **"Find order" box** that opens any order by reference (`CL-02417`).
**Builder**

**Where request data lives:** one `order_requests` table with a `kind`
(`cancel` or `refund`), rather than one table per kind. Both kinds share the
window, the statuses and the decision fields; one table means one undo rule
and one "one open request per order" index. **Builder**

**How a refund is processed:** in the admin's approve request, mirroring
checkout (transaction, provider call with none open, transaction). The
alternative, a background queue, needs a scheduler this app doesn't have.
**Builder**

## How it behaves

### States

```
order:    pending -> paid -> fulfilled
          pending -> cancelled            (declined payment, reconciliation; unchanged)
          paid    -> cancelled            NEW: admin cancels, or approves a cancel request

request:  open -> withdrawn               customer undoes, only while now() < undo_until
          open -> approved | declined     admin decides, only when now() >= undo_until

refund:   pending -> succeeded | failed   provider answered
          pending -> unknown              provider timed out; reconciliation resolves it
          unknown -> succeeded | failed
          failed  -> pending              explicit retry, next attempt on the same refund
```

### What the customer may do (computed in Python, sent in `CustomerOrderOut`)

| Order | Open request? | May ask to cancel | May ask for a refund |
|---|---|---|---|
| paid, not sent | no | yes | no |
| fulfilled (sent) | no | no | yes, while anything is left to refund |
| any | yes | no | no |
| any with an unresolved refund | – | no | no |
| pending, cancelled | – | no | no |

A customer may send another request when no open request or unresolved refund
obligation exists and the order is still eligible. **Builder**

### The cooling-off window

- A request stores the database creation time plus `CANCEL_UNDO_MINUTES` as
  `undo_until`. Nothing runs on a timer. The window is checked when someone acts.
- **Undo** uses a conditional update after locking the order and request.
  Require ownership, `status = 'open'`, and database decision time before
  `undo_until`. An existing withdrawal can be returned on replay.
- **Decide** uses the same pattern with decision time at or after `undo_until`.
  Sample the database clock after acquiring the locks. Zero rows means 409
  ("still cooling off" or "already decided").
- Both functions take an `as_of` argument for tests, as `orders.reconcile` does.

### Approving a refund request (the money path)

1. **Transaction 1:** lock the order, then payment and request. Check the
   window and exact-penny amount against the charge less all existing refund
   obligations, including failures awaiting retry. Mark the request `approved`
   and insert its single `pending` refund, then commit.
2. **No open application transaction:** call the provider with the original
   charge reference, persisted amount and key `commercelab-refund-{id}-{attempt_no}`.
3. **Transaction 2:** record the outcome for that attempt while its status is
   `pending` or `unknown`. A timeout marks it `unknown`.

The reconciliation command resumes authorized `pending` and `unknown` refunds
with their existing keys, including after a crash before the first call.
Charge reconciliation still uses lookup. **Builder**

### Cancelling a paid, unsent order

From an admin's "Cancel order" or an approved cancellation request:

1. **Transaction 1:** lock the order and payment. Require status `paid`, then
   set `cancelled` and its timestamp.
   Put the stock back: `on_hand += quantity` per line, with a `'return'` stock
   movement. `reserved` doesn't change: the reservations were `committed` at
   payment, so nothing is held for this order. Insert a `pending` refund for
   the full amount left. If it came from a request, mark the request
   `approved`.
2. and 3. As for a refund.

**An admin cancels while the customer has a cancellation request open
(Builder):** while it is cooling off, the admin's Cancel is refused (409) and
shown disabled, like Approve. The owner's rule is that nothing is decided until
the customer's window passes. After the window, the admin can approve the
specific request they reviewed. The direct Cancel endpoint checks the expected
request ID against the locked order before treating the action as approval. A refund
request can only exist on a sent order, which can't be cancelled, so the two
never meet.

### A refund that fails

The provider can decline a refund (a definite `failed`). Its amount remains
allocated to the existing obligation. **Retry refund** uses
`POST /admin/refunds/{id}/retry` with the observed attempt number. It advances
that failed attempt once and dispatches the same refund row with the next key.
The request stays `approved`. Staff see the refund in the attention queue
and the customer sees that the refund needs attention. The row keeps the
latest attempt details. **Owner** (one refund row), **Builder** (retry and copy)

### Repeat requests

There is at most one open request at a time. Creation accepts an idempotency key
per user submission so a network retry returns the original request even after
it is closed. Each fresh request has its own undo window. Customer and staff
order reads return recent history and retain the current actionable records.
**Builder**

### Marking an order sent

Lock the order row (`SELECT … FOR UPDATE`), then, in a later statement, check
that there is no open cancellation request, then `paid -> fulfilled`,
`fulfilled_at = now()`, `fulfilled_by` = the admin. Creating a request locks the same order row first.
**Lock first, check second**: under READ COMMITTED a later statement sees the
other transaction's committed request; a single `UPDATE … WHERE NOT EXISTS (…)`
would not, because its subquery keeps the old snapshot. A race test must force
both interleavings.

### The reconciliation race

Today, if a customer's retry is charging while reconciliation cancels the same
order, `_settle` finds the payment already settled as `failed`, returns
`False`, and `pay_order` ignores that: the charge's reference is never stored.
Reproduced on 11 December 2026.

When a definite `succeeded` charge arrives for a payment already settled as
`failed` with no provider reference, record it and create its full refund
obligation in one transaction. The order stays `cancelled` and stock is left
alone. The dashboard and order page show the automatic refund's current status.
The demo provider records its outcome durably on the payment row before
returning, so reconciliation can find a late success even if the original
response was lost or the API restarted. **Builder**

**How it is recorded (Builder):** the same payment row changes from `failed` to
`succeeded`, through a dedicated `payments.record_late_success(payment_id,
reference)` whose `UPDATE` matches only `status = 'failed' AND
provider_reference IS NULL`. Reconciliation creates this state when it
expires a checkout without a confirmed provider response. A provider-reported
decline always has a reference, so
it can never be overturned. The alternative, a second payment row, is
rejected: the charge was made under the first row's idempotency key, so a
second row would carry a key the provider has never seen, and `lookup()` on
the first row would contradict the database. `record_outcome` itself is
unchanged: an ordinary settlement still happens exactly once.

**What the customer sees on a cancelled order (Builder):** a confirmed decline
can show "You weren't charged". An expired checkout without a confirmed outcome
shows "Payment wasn't confirmed". A cancelled order with a successful charge
shows the refund's state: refunded, processing, or needs attention.

## Data (PostgreSQL)

`db.sql` remains the reset schema for disposable databases. Existing native and
Compose shops get a one-time additive SQL upgrade, rehearsed on a restored copy
before rollout. Preserve the shop and auth rows, order tokens, and stock.

**Rule for this section (Owner):** add a column only when no existing table
already records the fact. Anything the app can already work out from rows it
keeps is derived in Python, not copied. Each new column below names the
existing table or convention it follows.

### What is reused, not added

| Need | Comes from (existing) | So we do not add |
|---|---|---|
| Which customer asked | `order_requests.order_id → orders.customer_id → customers` (one row per email, see "Who asked") | a `customer_id` on requests |
| Which order a refund is for | `refunds.payment_id → payments.order_id` (already how the dashboard's `load_refunds` finds it) | an `order_id` on refunds |
| When an order was paid | `payments.updated_at` of its `succeeded` payment (as today) | a `paid_at` on orders |
| Who approved a request-backed refund | `refunds.request_id → order_requests.decided_by` | a second copy of the approver on the refund |
| How much is left to refund | `payments.amount` minus all refund obligations, computed under the payment row lock | a stored balance |
| Stock going back | `stock_movements` with the existing `'return'` reason and its existing `order_id` column; `inventory.on_hand` updated as `restock` does | any new stock table |
| An admin's name ("approved by demo") | `auth."user"` via the admin's Better Auth user id. Only Next.js (role `commercelab_auth`) can read schema `auth`, so the admin pages resolve ids to usernames there | a copied username in shop tables |
| Live dashboard updates | the existing `notify_shop_activity()` trigger function | anything but one more trigger |

### New table `order_requests`

Follows the shop's table conventions (`BIGINT` identity ids, `TEXT` + `CHECK`
statuses, `TIMESTAMPTZ` from `now()`).

| Column | Type | Why it is new, and the precedent it follows |
|---|---|---|
| `id` | `BIGINT` identity, primary key | **Owner** (its own id). As every table |
| `order_id` | `BIGINT NOT NULL → orders` | the request's only link to anything: the order, and through it the customer, the payment and the stock. As `reservations.order_id` |
| `client_key` | `UUID NOT NULL` | scoped to the order, identifies a retried submission |
| `kind` | `TEXT`, `CHECK (kind IN ('cancel', 'refund'))` | can't be derived later: the order's status moves on after the request |
| `reason` | `TEXT NULL` | the customer's words, recorded nowhere else. Required for `refund` (1 to 1000 characters after trimming), optional for `cancel` |
| `status` | `TEXT`, `open` / `withdrawn` / `approved` / `declined` | `withdrawn` and `declined` leave no other trace. As `reservations.status` |
| `created_at` | `TIMESTAMPTZ` default `now()` | **Owner** (system time). As `orders.created_at` |
| `undo_until` | `TIMESTAMPTZ NOT NULL` | `now() + CANCEL_UNDO_MINUTES` at insert. Stored rather than derived from `created_at`, so changing the setting never moves a deadline a customer has already been shown. Same rule as `reservations.expires_at` |
| `decided_at` | `TIMESTAMPTZ NULL` | when it was withdrawn, approved or declined. As `payments.updated_at` for settlement |
| `decided_by` | `TEXT NULL` | the admin's Better Auth user id (`AdminPrincipal.user_id`) for `approved`/`declined`; null for `withdrawn` (the customer did it) and for seeded history (no admin existed). Not a foreign key: `auth` is a separate schema the API role can't read |
| `admin_note` | `TEXT NULL` | up to 500 characters, shown to the customer. Recorded nowhere else |

- `UNIQUE (order_id) WHERE status = 'open'`: one open request per order. As `payments_one_success_per_order_idx`.
- `UNIQUE (order_id, client_key)`: one request per submission, including replays after a decision.
- `CHECK`s: `reason` present for `refund`; `decided_at` present exactly when the status isn't `open`; `decided_by` only on `approved`/`declined`.
- A statement-level trigger calling the existing `notify_shop_activity()`.

**Who asked.** `order_requests` stores no customer id of its own: the customer
is `orders.customer_id`, reached by joining on `order_id`. A copy would only
need extra constraints to keep it from disagreeing with the order. **Owner**

`customers` already has one row per email address (unique case-insensitively).
There are no customer accounts: guest checkout's `customers.find_or_create`
creates the row on first use, and later orders with the same email reuse it
without overwriting the stored name or phone. The customer id is never sent on
a public route (`OrderOut` leaves it out). The admin order page and the
dashboard's Requests panel show the customer's name and number through that
join.

A request comes from whoever holds the order's link, which is the only key, as
it is for viewing the order. So "who asked" means "this order's customer,
through their order link", not a proven sign-in. Proof of who acted lives on
the admin side (`decided_by`, `created_by`, `fulfilled_by`), because admins
sign in. Proving a request came from the customer would need customer accounts
or an emailed code. That is out of scope for this phase.

### Changed `orders`

| Column | Why it is new |
|---|---|
| `fulfilled_at TIMESTAMPTZ NULL` | sending happens in no other table, and the order page shows "Sent on 12 Dec" |
| `fulfilled_by TEXT NULL` | which admin marked it sent, as `decided_by`. **Builder** |
| `cancelled_at TIMESTAMPTZ NULL` | cancellation time, preserved when a late charge changes the payment outcome. **Builder** |

New fulfilments set `fulfilled_at` and `fulfilled_by`. New cancellations set
`cancelled_at`. A legacy fulfilment can have an unknown send date. The schema
allows populated timestamps only on the corresponding order status.

### Changed `payments`

`simulated_charge_outcome` is a nullable, checked demo provider receipt
(`succeeded` or `failed`). It records what the simulator did independently of
the lifecycle settlement and becomes readable by another process immediately.

### Changed `refunds`

| Column | Why it is new |
|---|---|
| `status` gains `unknown` | a timed-out refund, as `payments.status` |
| `provider_reference TEXT UNIQUE NULL` | the provider's id for the refund, as `payments.provider_reference` |
| `updated_at TIMESTAMPTZ` | when the outcome was recorded, as `payments.updated_at` |
| `request_id BIGINT UNIQUE NULL → order_requests` | the request this refund settles, when applicable |
| `source TEXT NOT NULL` | `request`, `admin_cancel`, `late_charge` or `historical` |
| `created_by TEXT NULL` | staff actor for a direct cancellation. A request-backed refund resolves the approver from the request |
| `attempt_no INTEGER NOT NULL DEFAULT 1` | current provider attempt for the stable refund row |

`reason` remains optional free text for historical refunds and the direct
cancellation note. The request owns its reason and decision note. The UI derives
the automatic refund label from `source`. Seeded and upgraded historical
refunds keep their existing reasons and use `source = 'historical'`.

**One link that must agree:** a refund reaches its order two ways,
`payment_id → payments.order_id` and `request_id → order_requests.order_id`.
`payments.create_pending_refund` takes the payment from the request's order,
and an invariant checks the two always agree.

### New and changed invariants (`tests/support/invariants.py`)

- the sum of refund obligations never exceeds the payment, including obligations with a failed attempt;
- a refund with a request belongs to a payment of that request's order;
- new fulfilments and cancellations have their order event timestamps;
- no order has more than one open request;
- an `approved` refund request has at least one refund; an `approved` cancellation request's order is `cancelled`;
- every succeeded payment on a cancelled order has refund obligations for its full amount;
- stock movements sum to `on_hand`. Each paid cancellation reverses the original sale once per order and product. A late charge on a pre-payment cancellation changes no stock.

## API (FastAPI; models in `api/models.py`, then `openapi.json`)

**Public, reached by the order's token** (`api/routes/orders.py`):

| Route | Does | Errors |
|---|---|---|
| `GET /orders/{token}` | public order details plus event timestamps, refund summaries, requests with their IDs and linked refund outcome, and available customer actions | 404 |
| `POST /orders/{token}/requests` | body `{kind, reason?}` and a UUID `Idempotency-Key` header. Creates or replays a request | 404, 409 (state or key conflict), 422 |
| `POST /orders/{token}/requests/{id}/withdraw` | undo, inside the window | 404, 409 (window over, or not open) |

**Admin, behind the JWT** (`api/routes/admin.py`):

| Route | Does |
|---|---|
| `GET /admin/dashboard` | as today, plus a `requests` panel: open requests, refunds needing attention and recent automatic refunds |
| `GET /admin/orders/{reference}` | one order for staff: lines, payment, refunds, requests, history, the actions allowed now |
| `POST /admin/orders/{reference}/fulfil` | mark sent; 409 if not `paid` or a cancellation request is open |
| `POST /admin/orders/{reference}/cancel` | body `{note?, expected_request_id?}`. Cancel and refund, with 409 if state or the open request changed |
| `POST /admin/requests/{id}/approve` | body `{amount?, note?}`. Require an exact-penny string for refund requests and omit it for cancellations. 409 if the request state or refundable balance conflicts |
| `POST /admin/requests/{id}/decline` | body `{note?}`; 409 if cooling off or decided |
| `POST /admin/refunds/{id}/retry` | body `{expected_attempt}`. Advance that failed attempt once on the same refund. 409 if status or attempt changed |

Admin actions that call the provider return the updated refund and its
settlement status. Checkout keeps a separate response with an explicit payment
outcome for replay. Money is a string in JSON, as everywhere. The implementation
plan fixes the payload and conflict details before contract freeze.

## Code: what goes where

| File | New or changed |
|---|---|
| `commercelab/data/db.sql`, `commercelab/data/2026-12-11-order-aftercare.sql` | fresh schema and additive upgrade for `order_requests` and changed order, payment and refund columns |
| `commercelab/config.py` | `cancel_undo_minutes` (default 30) |
| `commercelab/domain/requests.py` **new** | `create`, `withdraw`, `decline`, decision and eligibility rules |
| `commercelab/domain/orders.py` | `fulfil`, `cancel_paid`, `approve_request`, customer and admin order projections, and late-charge recovery |
| `commercelab/domain/payments.py` | Durable demo charge lookup, deterministic refund dispatch and versioned refund settlement and retry |
| `commercelab/domain/inventory.py` | `return_to_stock(order_id)`: lines back to `on_hand`, `'return'` movements |
| `commercelab/api/models.py`, `routes/orders.py`, `routes/admin.py`, `errors.py` | the routes above; new exceptions map to 409 |
| `commercelab/analytics/` (`load.py`, `dashboard.py`, `metrics.py`) | dashboard Requests panel and cohort-based refund share (see "Dashboard figures") |
| `scripts/seed.py` | a few requests in the history (cooling off, ready, declined, approved), a few orders cancelled after payment with their full refunds, one automatic refund after a late charge, and one `failed` refund. All written as rows that satisfy the new invariants. Deterministic, as now |
| `scripts/reconcile.py` | resumes committed refund attempts and reports payment and refund results separately |
| `tests/` | mirrors the above (see Testing) |
| `frontend/app/orders/[token]/page.tsx` | the customer's states (mockup part 1): ask to cancel, confirm, cooling off with countdown and Undo, waiting, answered; sent with the refund form |
| `frontend/app/api/orders/[token]/requests/…` **new** | Next.js relays for the two customer POSTs (as `/api/checkout` relays today) |
| `frontend/app/admin/orders/[reference]/page.tsx` **new** | the admin order page (mockup part 3) |
| `frontend/app/api/admin/orders/…`, `…/requests/…`, `…/refunds/…` **new** | mutation relays with the session's JWT (as `/api/admin/dashboard` does) |
| `frontend/components/admin/requests-panel.tsx` **new**, `dashboard.tsx` | the Requests panel; `live-orders.tsx` rows link to the order page; "Find order" box in `admin-header.tsx` |
| `frontend/lib/` | formatting the countdown and request states (with tests); `api-types.ts` regenerated |
| `frontend/e2e/` | one pass through the whole flow |
| `docs/architecture.md`, `README.md` | the new lifecycle; remove the "known gap"; tick "refund accounting" |

## The screens

Mockup parts 1 and 3 are the reference. In words:

- **Customer, paid and not sent:** the existing confirmation, plus "Changed
  your mind? You can ask us to cancel until we send it." and **Ask to cancel**.
  It asks once to confirm, saying the undo window's length.
- **Customer, cooling off:** "Cancellation requested" (or "Refund requested"),
  a panel "You can undo until 14:35" with a bar draining towards the deadline
  and "27 min left", and **Undo**. The bar and minutes tick in the browser from
  the server's `undo_until`; the server decides whether an undo counts.
- **Customer, window closed:** "… is with us", "Undo window closed at 14:35",
  "Check this page for our answer."
- **Customer, answered:** approved, declined or withdrawn. Show the staff note
  when present and distinguish processing, refunded and needs attention.
- **Customer, sent:** "Your order is on its way", with the dispatch date when known, and the
  refund form: "What happened?", a text box with a 1000-character count, **Send
  request**, "You'll have 30 minutes to undo it."
- **Admin dashboard:** a **Requests** panel: each open request with its order,
  kind, amount and either a "Cooling off · until 14:35" pill or "Ready to
  decide"; recent automatic refunds; rows open the order page.
- **Admin order page:** the request panel (cooling off: Approve and Decline
  disabled, with the bar and "You can decide from 14:35"; ready: the reason,
  an amount field showing "of £349.00 left to refund", a note, **Approve:
  refund £X** and **Decline**); the lines and payment; refunds so far; **Mark as
  sent** (disabled, with the reason, while a cancellation request is open);
  **Cancel order and refund £X** (disabled while a cancellation request is
  cooling off); a failed refund with **Retry refund**. Every request shows
  who asked (the customer's name and customer number), and every refund shows
  where it came from: "Customer request #31, approved by demo",
  "Cancelled by demo" or "Automatic: charged after cancellation".
- Both pages work at phone width (the dashboard already does).

Copy follows the house tone: short, plain, and promising only what the system
does. "Your bank may take a few days to show it" is the one line about the
outside world, and it is true of every card refund.

## Dashboard figures

Revenue and margin remain based on orders currently paid or fulfilled. Refund
share uses that same set of orders placed in the selected window, and counts
successful refunds on those orders as of the snapshot. An order cancelled
after payment and its refund leave that cohort together. **Builder**

## The simulated provider

`SimulatedProvider.refund()` always succeeds and returns a deterministic
reference for the same charge reference and attempt key. That lets the CLI
resume committed refunds after a restart. The simulator stores charge
receipts in PostgreSQL and derives the charge reference from the key.
Tests use `ScriptedProvider` to inject refund declines and lost responses.
The seed includes a failed refund as an attention-queue example. **Builder**

## Testing

As AGENTS.md sets out, sized to this phase:

- **Unit tests first** for every domain function, including the window
  boundaries (`as_of` just before and at `undo_until`), the refund cap, and
  each allowed-actions row.
- **Race tests** (waiting on `pg_stat_activity` for `Lock`, never sleeping):
  the refund cap and single-use retry version; fulfil against a new cancellation
  request, both orders; undo against decide at the deadline and after a lock
  wait; expiry against a late charge with a lost response.
- **Recovery and upgrade tests:** resume refund attempts across a process restart
  and preserve existing order, stock and auth rows on an upgraded copy.
- **Mutation checks** on the key mechanisms: the refund cap, the window checks,
  the late-charge recording, refund `unknown` on timeout.
- `assert_all_hold` after every test that changes orders, payments, refunds,
  requests or stock.
- **API tests** for every route, including 401 on every admin route and that
  no reason, note or refund appears on any public route except the order's own.
- **One e2e pass:** buy, ask to cancel, undo, ask again, advance past the window
  in the disposable test database, admin approves, the customer sees the refund; then
  send another order, request a refund, admin approves a partial amount.
- **Screenshots** of every customer state and both admin views, desktop and
  phone, in `docs/reviews/`.
- The strongest model reviews the money tasks (refunds, cancellation, the late
  charge); a mid-tier one reviews the rest.

## Left to the builder

- Error message wording, and the order of tasks in the plan (the contract
  freeze comes first: schema, models, `openapi.json`).
- The shape of the dashboard's Requests panel data, within `DashboardOut`.
- How many seeded requests, and which orders get them.
- Whether `cancel_paid` and `refund_order` share one three-step helper.
