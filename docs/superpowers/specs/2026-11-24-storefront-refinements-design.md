# Storefront refinements

24 November 2026 · Approved for native implementation · Based on the first delivery on `ui/stripe-level-review`.

## Intent and scope

A shopper should be able to see what is featured and what it costs, distinguish keyboards where the catalogue supports a comparison, continue browsing when a product sells out, and reach the first checkout field quickly on a phone. The first delivery already handles empty catalogue fields, blank brand filters and Featured column counts. Those behaviours are the baseline. [Storefront audit](../../reviews/2026-11-23-storefront-ui.md)

**Owner decision.** Use only facts we already have. PostgreSQL holds the customer-facing record for each product. A name, photograph, similar SKU or seed fixture is insufficient evidence for adding a specification to a live record. A sparse card is an acceptable outcome.

**Approaches considered.** The audit identified gaps that could be filled by authoring and approving a keyboard fact sheet. The owner chose to use recorded facts exclusively. A separate comparison page would add another destination to browse before choosing a product. The proposed design keeps the decision on the listing and uses the product page for detail. Product enrichment, reseeding, a checkout provider change and Docker recovery are outside this delivery.

## 1. Homepage

**Proposed owner decision.** Make the existing split composition the default at 768 px and wider. Lead with name, existing brand or category, recorded tagline if present, availability, and one link carrying the API price. Keep the product photograph on the right. Below 768 px, stack text and action above a shallower photo frame. Use the existing product image fallback when necessary. Keep the product recognisable in the mobile crop. Retire the review-only hero switch once adopted.

**Replace and add.** In `frontend/app/page.tsx`, remove the query-string choice between two hero components. Promote the reviewed markup from `components/home/split-hero.tsx` into the production `Hero` in `frontend/components/home/hero.tsx` and render it for the existing spotlight product. Replace the centred pair of product links with one price-bearing link. Add a hero-only image frame option to `frontend/components/product/product-image.tsx`: propose 16:9 below 768 px and the current 4:3 from 768 px up. Apply it to the fallback as well as the loaded image. Tiles and galleries keep the existing default. At a 358 px content width this saves about 67 px of vertical space. Update the split-preview browser test to exercise the ordinary home URL.

**Acceptance.** At 390 × 844 the name, price and action are visible without scrolling at default text size, and Featured starts higher than in the split prototype with the same product. At 768 px the two columns fit. At 1440 × 900 Featured begins in the first viewport for the reviewed keyboard. At enlarged text sizes allow wrapping and vertical growth. A long product name must remain readable and the action reachable. The existing no-featured-product path still works. [Desktop comparison](../../reviews/2026-11-23-hero-desktop.jpg) · [Phone comparison](../../reviews/2026-11-23-hero-phone.jpg)

## 2. Comparing keyboards

**Builder proposal.** On the keyboard category listing, show up to one labelled fact per tile, immediately below the name. Prefer Layout, then Connection, then Switches. Use the first nonblank value for the preferred label in the product's stored specs array, matching labels after trimming and case folding. Render the stored wording. Skip malformed entries and omit the line and its spacing when there is no match. The detail page remains the place to read the complete recorded specifications.

Return a nullable label/value pair named `comparison_spec` on each item of the paginated product listing. Extend the listing item type locally to that response. Other categories return null. Reuse the existing public spec shape. Select the value in the catalogue layer using the same page of products, without a product-detail request per card. Update OpenAPI and generated frontend types together. The existing data column suffices.

**Replace and add.** In `commercelab/domain/catalogue.py`, extend the paginated query in `list_products` to select the existing specs for the returned rows and attach the chosen pair after the shared card mapping. In `commercelab/api/models.py`, change only `ProductPage.items` from the shared card model to a listing-card subtype carrying `comparison_spec: SpecOut | None`. The products route already forwards listing items. Export the contract and regenerate the frontend types. In `frontend/app/c/[category]/page.tsx`, pass the pair to `ProductTile` for the keyboard listing. In `frontend/components/product/product-tile.tsx`, insert one optional `text-footnote text-ink-2` line between the name and the price/stock row, with visible label and value. Existing home collection callers omit the prop.

**Acceptance.** Cover a keyboard with multiple eligible values, a fallback to Connection, blank or absent values, and another category. The listing and detail page agree on every displayed value. Price, stock, order, filters and pagination retain their existing meanings. The sparse £199 keyboard can ship with just its existing card content.

## 3. A way forward from a sold-out product

For every sold-out product page, keep one stock badge, omit the quantity and add controls, and put a link in their place. For keyboards the link reads “Browse in-stock keyboards”. Derive the equivalent label and destination from the product's actual category. Open the first page of the category with only the availability filter selected, e.g. `/c/keyboards?in_stock=1`. This works from a direct product link as well as from a listing.

**Replace and add.** In `frontend/components/product/buy-box.tsx`, replace the disabled “Out of stock” button directly below `StockBadge` with the existing button styling wrapped around a Next.js link using `Button asChild`. Keep the badge above it. Restrict the quantity stepper and add handler to the purchasable branch. Compose the link from the product’s category slug and the listing query helper in `frontend/lib/listing-params.ts`; use the category title for its accessible text. The destination in `frontend/app/c/[category]/page.tsx` already implements filtering and “Clear filters”.

**Acceptance.** Keyboard activation opens the filtered listing, includes purchasable low-stock items, excludes sold-out items, and leaves the bag unchanged. Refresh retains the filter. Browser Back returns to the product. If the category has no available products, show the existing filtered empty state with “Clear filters” leading to the full category. In-stock and low-stock pages retain the purchase controls.

## 4. Shorter checkout on small screens

Below the existing two-column checkout breakpoint (`lg`), show a collapsed “Order summary” before Contact. Its toggle includes the total unit count and the current server-quoted total whenever available. Count accepted quantities for the current bag, or requested quantities for a locked payment attempt. Distinguish unknown quantity from zero. While updating, identify a stale quote as updating. If a total cannot be confirmed, show a short status in its place. Expanding reveals the existing lines, VAT, delivery and available actions. Desktop keeps the full summary beside the form.

Group company and VAT number under “Buying for a business?” in the address section, after the core address fields. Apply this grouping at every width. Open it for prefilled business details or a business-field error. Collapsing retains entered values and submission semantics. Preserve input labels, identifiers and autocomplete attributes. On client or server validation, open the group before focusing an invalid field inside it. Disclosures expose their state to assistive technology and work with the keyboard.

**Replace and add.** In `frontend/components/checkout/order-summary.tsx`, replace the always-expanded mobile item breakdown with a toggle above the existing details. Keep one instance of the rows and warnings. Derive the compact header from the same quote or locked request and the same total-visibility check as the expanded summary. Below `lg`, expand when a new stock warning arrives. At `lg` and above, show the details in the existing sticky column. In `frontend/components/checkout/checkout-form.tsx`, move the existing company and VAT inputs from before address line 1 to a disclosure after the core address fields. Use explicit non-submit buttons and stable panel IDs. Route both client and server invalid-field focus through the same open-then-focus path. Retain the existing input state, quote and retry handlers.

**Acceptance.** With one quoted item at 390 × 844, Contact and its email field are visible on entry. Exercise multiple units, missing and stale quotes, opening and closing details, autofill, restored business values and validation focus. A stock correction or removal automatically reveals the relevant summary warning, including when the removed line is gone. A payment retry shows the locked request even if the bag has changed. Amount visibility follows the existing exact-quote checks. Opening panels or resizing never submits, clears inputs, changes a payment key or repeats a charge.

## Micro-task — enforce storefront colour tokens

**What exists.** The root layout imports `frontend/app/globals.css` on every storefront route. Its Tailwind theme defines colour roles, type sizes, radii and container width. It also supplies `headline`, `shop-container`, base focus outlines and reduced-motion rules. These take effect in the browser. Component utilities can still override them or introduce new visual values. The existing `frontend/lib/utils.test.ts` checks class merging. The ESLint configuration loads Next.js and TypeScript rules. This checkout has no tracked GitHub Actions workflow or token-usage lint rule. [Stylesheet](../../../frontend/app/globals.css) · [Root import](../../../frontend/app/layout.tsx) · [Lint configuration](../../../frontend/eslint.config.mjs)

**Placement.** Deliver this independently before styling the four storefront changes so each can use the same lint check.

**Change.** Register a local ESLint rule in `frontend/eslint.config.mjs` that catches hard-coded colour literals in storefront JSX class expressions, including conditional strings, and inline style colour declarations. Keep palette definitions in `frontend/app/globals.css`. Component-specific image ratios, grid layouts and breakpoints remain local.

**Done when.** Rule tests reject `text-[#424245]` in both direct and conditional classes and reject `style={{ color: "#424245" }}`. They accept `text-ink-2`, `style={{ color: "var(--color-ink-2)" }}` and `aspect-[16/9]`. Verify that the existing frontend `npm run lint` fails on a temporary violating component and passes after the violation is removed. Remote merge settings and broader typography or spacing rules are outside this micro-task.

## Verification and approval

Use isolated fixtures for sparse records, sold-out categories and payment outcomes. Run catalogue and API contract tests for the listing change, frontend unit tests for state and rendering, and browser tests for the three viewport widths, filtered navigation, and checkout recovery. Manually check the image crop, keyboard order, visible focus in forced colours and a screen-reader announcement of each disclosure. Keep test orders in the E2E database. Review the homepage alongside the saved screenshots using the same product where possible.

Approval covers the proposed homepage default, listing fact priority, sold-out action and checkout disclosures. Exact crop, spacing and component boundaries are builder decisions within the acceptance checks. Implementation planning follows owner approval.
