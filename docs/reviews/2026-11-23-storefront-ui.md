# CommerceLab storefront UI review

23 November 2026 · Based on main at 96045c7

The shop already has a clear visual language. The restrained type, warm studio photographs, consistent prices and readable stock labels work together. The first investment should be in the path from seeing a product to choosing it. Right now the homepage gives a shopper two ways into the same page, most live products have no information below the photo, and a sold-out item gives the shopper little help finding an alternative.

![Current desktop sold-out product and homepage, alongside mobile checkout](2026-11-23-storefront-screens.jpg)

## What I checked

I inspected the live home page, keyboard listing, low-profile keyboard, sold-out Marlow numeric keypad and checkout with one keyboard in a temporary bag. Chromium ran at 1440 × 900 and 390 × 844. All ten layouts fit the viewport without horizontal page overflow. I also opened the phone brand menu and bag. Order submission, assistive technology, other browsers and performance profiling were outside this walkthrough.

## Build order

| Priority | Evidence | Proposed change and acceptance check |
|---|---|---|
| 1. Handle partial catalogue records | The live hero shows “New from”; the keyboard Brand menu offers an empty checkbox alongside Marlow. Of 27 active products, 24 lack a brand, tagline, description and specs. The low-profile keyboard page still renders “About this”. | Omit empty labels, sections and their spacing. Remove blank brand values from the facet options at their source. Test a legacy item and a fully populated item side by side. Every visible filter must have a name and narrow the results. |
| 2. Give the storefront a recognisable composition | The hero centres a name, two links to the same product, then a catalogue photo. Featured has three products in a four-column desktop grid. The grid tiles already display the useful basics of price and availability. | Prototype one split desktop hero with a close product crop on one side, name, one verified differentiator and one “View keyboard · £75.90” action on the other. On mobile place identity, price and action together with the image. Fit the featured grid to its actual item count. Compare at 390, 768 and 1440 px using today's data before adopting the layout. |
| 3. Help shoppers compare and recover | The £199 Limited Edition Keyboard and £129 wireless model have photos and prices, but neither has a spec sheet. The Marlow keypad shows “Out of stock” twice and the disabled button ends the purchase path. | Start with the keyboard category. Populate approved facts about layout, connectivity and dimensions where available. Surface one distinguishing attribute per tile. On sold-out pages keep the stock status and offer “Browse in-stock keyboards” linked to the existing filtered category. Verify keyboard navigation, filter persistence and that the unavailable product cannot be added. |
| 4. Shorten mobile checkout | The desktop summary is useful beside the form. On a 390 px phone, a single-item bag occupies about the first third of the screenshot before the contact section. Optional company and VAT fields precede address line 1. | Collapse mobile order details behind an accessible summary that always shows quantity and total. Group the optional business fields under “Buying for a business?”. Keep entered values on collapse and reveal any invalid hidden field. Test autofill, keyboard focus after validation, stock changes and payment retries. Preserve the existing server quote and payment state handling. |

**Implementation seams.** Hero composition and links live in `frontend/components/home/hero.tsx:23`; collection layout in `frontend/components/home/collection-band.tsx:34`; brand options in `frontend/components/listing/filter-bar.tsx:96`; empty product details in `frontend/app/p/[slug]/page.tsx:62`; sold-out action in `frontend/components/product/buy-box.tsx:67`; summary placement and optional fields in `frontend/components/checkout/checkout-form.tsx:639` and `:699`.

**Design benchmark.** The approved storefront direction is product-as-hero. Keep that photographic emphasis. Stripe's Checkout demonstrates two transferable qualities here: an amount attached to the action, and a responsive form that helps shoppers enter details and recover from mistakes. Use these as acceptance criteria for our checkout. For the hero, evaluate whether a first-time visitor can identify the product, price and next action from one screen. [Stripe Checkout](https://stripe.com/payments/checkout) · [Original storefront design](../superpowers/specs/2026-11-21-storefront-design.md)

## Where the 21st.dev CLI earns its place

The installed package is `@21st-dev/cli` 1.18.0. Running `21st review frontend --json` covered 82 files and returned seven errors, 17 warnings and 20 suggestions. All seven errors were outline-removal matches. Both the gallery thumbnail and quantity stepper explicitly provide a replacement focus-visible ring. Other matches include programmatically focused alerts and a read-only field skipped by Tab. Check actual keyboard visibility, including forced-colours mode, before changing these. The scanner also flagged palette declarations in the project's token file. The raw count does not measure visual polish. [Gallery](../../frontend/components/product/gallery.tsx) · [Quantity stepper](../../frontend/components/cart/quantity-stepper.tsx) · [Theme](../../frontend/app/globals.css)

A live catalogue metadata search for “product gallery” returned two worthwhile references. Study the split composition of Featured Product Showcase for the hero; build the prototype with CommerceLab's existing image, price and button primitives. Product Category Showcase is a secondary reference for category navigation if browsing proves hard in user testing. Neither result establishes a need for a new dependency. Use catalogue search for composition options and the CLI review for regression leads, then judge the result on the running shop. [Featured Product Showcase](https://21st.dev/@ziegfiroyt/components/ecommerce5) · [Product Category Showcase](https://21st.dev/@shadcnspace/components/product-category-04)

**First reviewable delivery.** Fix the empty-content and filter paths, then show one home-page prototype alongside today's page at phone and desktop sizes. Decide on the art direction from that comparison before changing product tiles or checkout. The audit itself changed only these review materials.

## First design comparison

Each pair shows the live shop on the left and the branch prototype on the right, using the same keyboard, price and product photo. The prototype presents the price in one link to the product page and includes the current API stock status. At desktop width the Featured section enters the first viewport. On a phone the copy and button sit above the photograph. The photo takes more vertical space than the original mobile crop.

[Desktop comparison](2026-11-23-hero-desktop.jpg) · [Phone comparison](2026-11-23-hero-phone.jpg)

In the running review environment, open [the centred layout with the content fixes](http://localhost:3001/) or [the split hero](http://localhost:3001/?hero=split). This preview uses a separate API with read-only database sessions. Use the live shop on port 3000 for purchases. The branch handles missing catalogue metadata at render time; adding product specifications requires verified catalogue facts.
