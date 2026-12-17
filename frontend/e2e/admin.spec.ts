// The admin dashboard end to end: staff sign-in, the live dashboard, the category
// filter, and the backend refusing a request with no token.

import { expect, test, type BrowserContextOptions } from "@playwright/test";

import { ADMIN, allProducts, apiUrl, createAdmin, placeOrderViaApi, resetDatabase, signIn } from "./support";

// Better Auth allows three sign-ins per ten seconds, so the form is driven only where
// it is the thing under test (the first three sign-in tests); every other test starts
// from a session saved here.
let session: BrowserContextOptions["storageState"];

test.beforeAll(async ({ browser }) => {
  resetDatabase();
  createAdmin();
  const context = await browser.newContext();
  await signIn(await context.newPage());
  session = await context.storageState();
  await context.close();
});

test.use({ storageState: undefined });

async function signedIn(browser: import("@playwright/test").Browser) {
  const context = await browser.newContext({ storageState: session });
  return { context, page: await context.newPage() };
}

test("signed-out /admin redirects to sign-in", async ({ page }) => {
  await page.goto("/admin");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fadmin/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("wrong password shows the mismatch message", async ({ page }) => {
  await page.goto("/sign-in?next=%2Fadmin");
  await page.getByLabel("Email").fill(ADMIN.email);
  await page.getByLabel("Password").fill("not-the-password-at-all");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("That email and password don't match.")).toBeVisible();
  await expect(page).toHaveURL(/\/sign-in/);
});

test("sign in shows the dashboard with nine categories and a revenue figure", async ({ page }) => {
  await signIn(page);
  await expect(page.getByLabel("Headline figures").getByText("Revenue", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Headline figures")).toContainText("£");
  const pills = page.getByRole("navigation", { name: "Category" }).getByRole("link");
  await expect(pills).toHaveCount(10); // All + nine categories
  await expect(pills.first()).toHaveText("All");
  await expect(page.getByText("Live orders")).toBeVisible();
});

test("an order placed in the shop appears on the dashboard within 5 seconds", async ({ browser, request }) => {
  const { context, page } = await signedIn(browser);
  await page.goto("/admin");
  const feed = page.locator("ol").filter({ has: page.locator("time") }).first();
  const revenue = page.getByLabel("Headline figures").locator("div", { hasText: /^Revenue/ }).first();
  const before = await revenue.innerText();

  // A product the seed's recent orders are unlikely to list as the only line.
  const product = (await allProducts(request)).find((p) => p.sku === "OR-H1-BLK")!;
  await placeOrderViaApi(request, [{ product_id: product.id, quantity: 2 }]);

  await expect(feed.getByText(new RegExp(`${product.name} ×2`)).first()).toBeVisible({ timeout: 5_000 });
  await expect(revenue).not.toHaveText(before, { timeout: 5_000 });
  await context.close();
});

test("category filter changes the figures and the URL", async ({ browser }) => {
  const { context, page } = await signedIn(browser);
  await page.goto("/admin");
  const kpis = page.getByLabel("Headline figures");
  const before = await kpis.innerText();
  const keyboards = page.getByRole("navigation", { name: "Category" }).getByRole("link", { name: "Keyboards", exact: true });
  await keyboards.click();
  await expect(page).toHaveURL(/category=keyboards/);
  await expect(keyboards).toHaveAttribute("aria-current", "page");
  await expect(kpis).not.toHaveText(before);
  await context.close();
});

test("expired session redirects to sign-in", async ({ browser, request }) => {
  const { context, page } = await signedIn(browser);
  await page.goto("/admin");
  await expect(page.getByText("Live orders")).toBeVisible();
  await context.clearCookies();
  const product = (await allProducts(request))[0]!;
  await placeOrderViaApi(request, [{ product_id: product.id, quantity: 1 }]);
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fadmin/, { timeout: 15_000 });
  await context.close();
});

test("backend admin route without a token is 401", async ({ request }) => {
  const res = await request.get(apiUrl("/admin/dashboard"));
  expect(res.status()).toBe(401);
});

test("insights page shows forecast, supply-chain tables, RFM, and basket affinity and switches horizon", async ({
  browser,
}) => {
  const { context, page } = await signedIn(browser);
  await page.goto("/admin");
  await page.getByRole("navigation", { name: "Admin sections" }).getByRole("link", { name: "Insights" }).click();
  await expect(page).toHaveURL(/\/admin\/insights$/);
  await expect(page.getByRole("heading", { name: "Insights & Supply Chain" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Demand forecast (14 days)" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Order more/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Order less/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Customer segments (RFM)" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Basket affinity/ })).toBeVisible();

  await page.getByRole("navigation", { name: "Forecast horizon" }).getByRole("link", { name: "30 days" }).click();
  await expect(page).toHaveURL(/\/admin\/insights\?horizon=30$/);
  await expect(page.getByRole("heading", { name: "Demand forecast (30 days)" })).toBeVisible();
  await context.close();
});
