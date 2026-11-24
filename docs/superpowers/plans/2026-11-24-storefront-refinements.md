# Storefront refinements implementation plan

> **Execution method:** Native, using `superpowers:executing-plans` after owner approval. One implementer works through the checkboxes in this checkout. Independent reviewers inspect the task diffs and the integrated result.

**Goal.** Take a shopper from the featured product to a usable checkout with clear product facts, an alternative when stock runs out, and fewer fields in the way on a phone.

**Architecture.** PostgreSQL supplies the existing catalogue facts. FastAPI adds one field to listing items. Next.js renders those facts using the existing theme and keeps checkout disclosures separate from quote and payment state.

**Stack.** Local PostgreSQL 17, Python with uv, Next.js and npm, ESLint, Vitest and Playwright. [Design spec](../specs/2026-11-24-storefront-refinements-design.md)

## Global constraints and native setup

- Use the current `ui/stripe-level-review` working tree, including its uncommitted audit fixes and split-hero prototype. Capture the baseline diff, including untracked source files, before implementation so reviewers can distinguish each task. Commit and push only on owner request.
- Read `docs/architecture.md` before changing domain code. No catalogue writes, backfill, schema migration or shop reset. Source only existing per-product facts.
- At the root, check `pg_isready -h localhost`; use `uv sync --locked` and, from `frontend/`, `npm ci` if dependencies are missing. Use the existing Chromium installation or install the matching Playwright Chromium if absent.
- Export `TEST_DATABASE_URL=postgresql://localhost/commercelab_refinements_test` and `E2E_DATABASE_URL=postgresql://localhost/commercelab_refinements_e2e`. Use unused local ports, e.g. `E2E_API_PORT=8164`, `E2E_WEB_PORT=3164`, reserving 3165 for the backend-down checks. Export these for every test invocation. Create the dedicated E2E database with `createdb commercelab_refinements_e2e` if absent. Pytest manages its own test database. Playwright fetches fixture images, resets its E2E database, starts uvicorn, builds Next.js and starts both web servers. Docker and the live shop are outside this workflow.
- Commands beginning with npm or npx run from `frontend/`; uv commands run from the repository root. For each task run the named regression first, confirm it detects the old behaviour, implement, rerun it and record the result. Give the reviewer the task and its diff before proceeding.

## Review focus

1. Conditional styling must catch colour literals while preserving CSS variables and image ratios (task 1).
2. Missing photos and long names must still yield a usable hero at mobile width and enlarged text (task 2).
3. Duplicate, malformed or blank specs must never create an invented attribute or alter paging (task 3).
4. A category with zero available products must give the shopper a working escape route (task 5).
5. A warning on a removed line, or a locked attempt after a bag change, must remain understandable in the compact checkout (task 6).

## 1. Micro-task — enforce colour tokens

- [x] Add `frontend/lib/storefront-colours.test.ts` testing the actual ESLint configuration via `ESLint.lintText` with a storefront TSX filepath. Reject direct and conditional `text-[#424245]`, literal RGB/HSL arbitrary colours, and `style={{ color: "#424245" }}`. Accept `text-ink-2`, `var(--color-ink-2)` in an inline colour, and `aspect-[16/9]`. Assert the reported rule ID. Run `npm test -- lib/storefront-colours.test.ts` for red.
- [x] Add `frontend/eslint-rules/no-literal-colours.mjs` as a local ESLint rule and register `storefront/no-literal-colours` at error level in `frontend/eslint.config.mjs` for app and component JSX/TSX. Inspect JSX class strings, including literals nested in conditionals and class-composition calls, and literal inline style colour values. Palette declarations stay in `app/globals.css`.
- [x] Rerun the focused tests. Prove `npm run lint` fails with a temporary violating component and passes after removing the probe. For genuine existing violations use an equivalent theme role and review the affected rendering.

## 2. Adopt the split homepage

- [x] Update `frontend/e2e/home.spec.ts`: replace the centred two-link and query-preview expectations with “homepage shows one priced action”. Assert one product link, its API price and destination at `/`. Test frame width/height near 16/9 at 390 × 844 and 4/3 at 768 and 1440 px. Check the action is on screen on mobile and Featured starts inside 1440 × 900. Run `npm run e2e -- e2e/home.spec.ts`.
- [x] In `frontend/components/home/hero.tsx` promote the reviewed `SplitHero` markup to `Hero({ product }: { product: ProductDetail })`; remove the redundant preview component and query switch in `frontend/app/page.tsx`. Preserve empty spotlight handling, brand/category fallback and optional tagline. In `frontend/components/product/product-image.tsx` add `frame?: "standard" | "hero"`, default standard. Apply the responsive aspect to the wrapper shared by the image and fallback. Preserve other callers’ 4:3 frame.
- [x] Update any hero imports and legacy copy assertions in `frontend/components/product/catalogue-content.test.ts`. Exercise missing image, missing brand/tagline, empty spotlight and long name. Rerun home E2E plus `npm test -- components/product/catalogue-content.test.ts`. Compare with the saved phone/desktop compositions on matching product data; check the mobile frame reduction and readability at 200% zoom.

## 3. Freeze the keyboard listing contract

- [x] In `tests/domain/test_catalogue.py` add `test_listing_selects_first_recorded_keyboard_comparison_spec` and sparse/malformed/non-keyboard cases. For duplicate Layout rows use first nonblank; match trimmed case-folded labels; priority Layout, Connection, Switches. Preserve stored wording. In `tests/api/test_catalogue_routes.py` assert `comparison_spec` is a required nullable field on every listing item, and ordinary product cards retain their current shape. Exercise a mixed-category listing, paging and existing sorting. Run `uv run pytest -q tests/domain/test_catalogue.py tests/api/test_catalogue_routes.py`.
- [x] In `commercelab/domain/catalogue.py` add `ListingCard(ProductCard)` with `comparison_spec: Spec | None` and `_comparison_spec(category: str, specs: object) -> Spec | None`. Extend only the paginated row selection/mapping to use stored specs from that same query. Update `ProductListing.items`. In `commercelab/api/models.py` introduce `ListingCardOut(ProductCardOut)` with `comparison_spec: SpecOut | None`; use it in `ProductPage.items`. Inspect `commercelab/api/routes/products.py` for passthrough. No change to detail, collection or quote contracts.
- [x] Run `uv run python -m scripts.export_openapi`, then `npm run gen:api`. Review `openapi.json` and `frontend/lib/api-types.ts` together. Rerun the focused tests and `uv run pytest -q tests/api/test_openapi_export.py`. Freeze this interface before task 4.

## 4. Put one recorded fact on keyboard tiles

- [x] In `frontend/components/product/catalogue-content.test.ts` add “keyboard comparison appears between name and price” and “sparse tile omits comparison row”; assert that a tile with no comparison prop keeps the collection rendering. Run the focused Vitest file.
- [x] In `frontend/components/product/product-tile.tsx` accept `comparisonSpec?: ProductPage["items"][number]["comparison_spec"]` using `frontend/lib/types.ts`. Render the stored label/value below the name using `text-footnote text-ink-2` only when supplied. Pass it from `frontend/app/c/[category]/page.tsx` on the keyboards route.
- [x] In `frontend/e2e/listing.spec.ts` add “keyboard card matches recorded detail spec”. Compare against one populated product’s API detail and verify a sparse fixture leaves no empty row. Rerun focused Vitest and `npm run e2e -- e2e/listing.spec.ts`.

## 5. Replace the sold-out purchase control

- [x] Update “sold-out product cannot be added” in `frontend/e2e/product-and-bag.spec.ts`. Expect one stock badge, zero purchase controls, and a link to the current category with only `?in_stock=1`. Activate by keyboard, refresh the listing, then go back; verify bag contents. Cover low stock and the all-sold-out filtered empty state with a disposable fixture that restores its stock. Run `npm run e2e -- e2e/product-and-bag.spec.ts`.
- [x] In `frontend/components/product/buy-box.tsx` use `Button asChild` with a Next link on the sold-out branch. Build the path from the product category and `toSearch(parseListingParams({ in_stock: "1" }))` from `frontend/lib/listing-params.ts`; derive “Browse in-stock keyboards” or its equivalent from the category title. Keep stock badge and existing purchasable controls. Verify “Clear filters” returns to the full category. Rerun the focused suite.

## 6. Compact checkout summary

- [x] Add a Vitest table in `frontend/components/checkout/compact-summary.test.ts` for `compactSummary(quote: CartQuote | null, request?: CartLine[]): { units: number | null; total: string | null }`. Assert null/null for a missing regular quote, zero units for an empty confirmed bag, accepted counts after clamping, and the requested count with a null total on a locked mismatch. An exact locked match returns the server total. Run `npm test -- components/checkout/compact-summary.test.ts` for red; implement in adjacent `compact-summary.ts` using the existing exact-quote predicate, rerun for green, and reuse the result in the compact header.
- [x] Add mobile cases in `frontend/e2e/checkout.spec.ts`: “compact summary counts units and opens on a stock correction” and “compact summary prices only its locked request”. Assert collapsed initial state at 390 × 844, visible email, two units on one line counted as two, stale/loading status, unknown versus zero, removal warning, and no amount on a locked mismatch. Run `npm run e2e -- e2e/checkout.spec.ts -g "compact summary"`.
- [x] In `frontend/components/checkout/order-summary.tsx` keep the current props and one set of rows. Use one accessible, non-submit toggle below `lg`. In regular mode sum accepted quote quantities; while locked sum requested quantities even if quoted rows are missing. Reuse the current exact-quote test for totals. Display “Updating…” for a stale quote and a short confirmation status for unavailable prices. Open details for incoming stock corrections/removals; desktop always shows them. Preserve the locked-attempt heading and warning when a row disappears.
- [x] Rerun the compact tests and existing checkout stock/retry tests. Resize across `lg` after expanding; assert one set of line controls, retained form state and zero payment submissions from the toggle.

## 7. Group optional business fields

- [x] In `frontend/e2e/checkout.spec.ts` update the existing business-field fill helper to open the group when needed. Add “business disclosure retains values and reveals invalid field”. Exercise collapse, expand, submission with retained data, restored data and client/server validation. Assert the group opens before an invalid child receives focus. Run `npm run e2e -- e2e/checkout.spec.ts -g "business disclosure"`.
- [x] In `frontend/components/checkout/checkout-form.tsx` move the existing company and VAT inputs after the core address fields. Use a non-submit “Buying for a business?” button with expanded state and panel ID. Keep controlled values and autocomplete attributes. Open for prefilled/restored details and business errors. Route both invalid-field paths through a local reveal-and-focus handler before the next frame’s focus call. Keep the other validation and payment paths intact.
- [x] Rerun all of `npm run e2e -- e2e/checkout.spec.ts`. Check autofill, submission payload and retry key reuse. Verify keyboard operation, autofill and focus visibility in forced colours.
- [ ] Confirm spoken VoiceOver announcements. The session verified the browser accessibility tree, but macOS did not expose VoiceOver speech output to the test window.

## Integrated native gate

- [x] Run `uv run pytest -q`, `uv run ruff check .`, `npm test`, `npm run lint`, and `npm run e2e` with the isolated environment above. Playwright’s production build is part of this gate.
- [x] Check generated types reproducibly. During uncommitted development save a copy of the intended generated file, run `npm run gen:api`, compare byte-for-byte, then run `npx tsc --noEmit`. The repository’s `npm run typecheck` compares the generated file with the Git index; run that normal gate once the intended generated update is staged for an owner-requested commit. Record the exact checks performed.
- [x] Review desktop, tablet and mobile screenshots with the corresponding fixture identity and viewport. Run `git diff --check`. A fresh reviewer inspects the integrated diff against the spec and five review-focus cases. Present results for owner review before any merge.

## Native verification record

The final integrated run passed 367 backend tests, 117 frontend unit tests and 102 browser tests. Ruff, ESLint, generated-type reproducibility, TypeScript and the production build passed. The branch contains the implementation and review fixes as uncommitted changes.

Review fixes covered malformed detail specs, discontinued-item warnings, stale versus failed quotes, inline conditional and variant colours, and phone overflow at 200% text size. Chrome filled the address and company from a synthetic autofill profile. The company value survived closing and reopening its group. The order summary exposed its quantity and price to the accessibility tree and had a 2 px visible outline in forced colours.

The screenshots use the isolated native seed fixture. [Phone](../../reviews/2026-11-24-home-390.jpg) · [Tablet](../../reviews/2026-11-24-home-768.jpg) · [Desktop](../../reviews/2026-11-24-home-1440.jpg)
