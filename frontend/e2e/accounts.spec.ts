// Customer accounts, sign-in/sign-up, role enforcement, and security checks end to end.

import { expect, test, type BrowserContextOptions } from "@playwright/test";

import {
  ADMIN,
  TEST_CUSTOMER,
  allProducts,
  createAdmin,
  placeOrderViaApi,
  resetDatabase,
  seedCart,
  signIn,
} from "./support";

const CUSTOMER = {
  name: "Maya Patel",
  email: TEST_CUSTOMER.email, // deliberately same email as a prior guest order
  password: "customer-password-1234",
} as const;

let adminState: BrowserContextOptions["storageState"];
let customerState: BrowserContextOptions["storageState"];
let guestOrderRef: string;
let productId: number;

test.beforeAll(async ({ browser, request }) => {
  resetDatabase();
  createAdmin();

  const product = (await allProducts(request)).find((p) => p.sku === "HD-QUILL-GRY")!;
  productId = product.id;

  // Place a guest order using CUSTOMER.email BEFORE the account signs up.
  const guestOrder = await placeOrderViaApi(request, [{ product_id: productId, quantity: 1 }]);
  guestOrderRef = guestOrder.reference;

  // Save an admin session once to stay well under Better Auth's rate limit.
  const adminCtx = await browser.newContext();
  await signIn(await adminCtx.newPage());
  adminState = await adminCtx.storageState();
  await adminCtx.close();

  // Register the customer via the real sign-up form and save their session.
  const custCtx = await browser.newContext();
  const page = await custCtx.newPage();
  await page.goto("/sign-up");
  await page.getByLabel("Full name").fill(CUSTOMER.name);
  await page.getByLabel("Email").fill(CUSTOMER.email);
  await page.getByLabel("Password").fill(CUSTOMER.password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/account$/);
  customerState = await custCtx.storageState();
  await custCtx.close();
});

test.use({ storageState: undefined });

test("wrong customer password and unknown email are rejected without setting a session", async ({
  page,
  context,
}) => {
  await page.goto("/sign-in");
  await page.getByLabel("Email").fill(CUSTOMER.email);
  await page.getByLabel("Password").fill("wrong-password-xyz");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("That email and password don't match.")).toBeVisible();
  await expect(page).toHaveURL(/\/sign-in/);
  expect(
    (await context.cookies()).some((c) => c.name.includes("session_token")),
  ).toBe(false);

  await page.getByLabel("Email").fill("nobody@example.invalid");
  await page.getByLabel("Password").fill("wrong-password-xyz");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("That email and password don't match.")).toBeVisible();
});

test("client-injected Authorization headers and role escalation payloads are rejected", async ({
  request,
  baseURL,
}) => {
  // Forged Bearer token without a session cannot reach admin relays.
  const forgedDash = await request.get("/api/admin/dashboard", {
    headers: { Authorization: "Bearer eyJhbGciOiJub25lIn0.eyJzdWIiOiJ4Iiwicm9sZSI6ImFkbWluIn0." },
  });
  expect(forgedDash.status()).toBe(401);

  const forgedEvents = await request.get("/api/admin/events", {
    headers: { Authorization: "Bearer forged-admin-jwt" },
  });
  expect(forgedEvents.status()).toBe(401);

  // Attempting to self-assign role="admin" on sign-up must still produce a customer.
  const signUp = await request.post("/api/auth/sign-up/email", {
    headers: { origin: baseURL! },
    data: {
      name: "Escalation Attempt",
      email: "escalate@example.invalid",
      password: "escalation-password-123",
      role: "admin",
    },
  });
  expect(signUp.ok()).toBe(true);
  const body = (await signUp.json()) as { user?: { role?: string } };
  expect(body.user?.role).toBe("customer");

  // Attempting to promote via update-user must not grant admin access.
  await request.post("/api/auth/update-user", {
    headers: { origin: baseURL! },
    data: { role: "admin" },
  });
  const dash = await request.get("/api/admin/dashboard");
  expect(dash.status()).toBe(403);
});

test("signed-out /account redirects to /sign-in with next=/account", async ({ page }) => {
  await page.goto("/account");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Faccount/);
});

test("signed-in customer is blocked from /admin and all /api/admin/* routes", async ({
  browser,
  baseURL,
}) => {
  const context = await browser.newContext({ storageState: customerState });
  const page = await context.newPage();

  // /admin and /admin/insights both return HTTP 403 and render Staff access only (no redirect loop)
  const adminNav = await page.goto("/admin");
  expect(adminNav?.status()).toBe(403);
  await expect(page.getByRole("heading", { name: "Staff access only" })).toBeVisible();
  await expect(page).toHaveURL(/\/admin$/);

  const insightsNav = await page.goto("/admin/insights");
  expect(insightsNav?.status()).toBe(403);
  await expect(page.getByRole("heading", { name: "Staff access only" })).toBeVisible();
  await expect(page).toHaveURL(/\/admin\/insights$/);

  // Admin API relays return 403 for the customer session
  expect((await context.request.get("/api/admin/dashboard")).status()).toBe(403);
  expect((await context.request.get("/api/admin/events")).status()).toBe(403);
  expect(
    (
      await context.request.post(`/api/admin/orders/${guestOrderRef}/fulfil`, {
        headers: { origin: baseURL! },
        data: {},
      })
    ).status(),
  ).toBe(403);

  await context.close();
});

test("customer account isolates prior guest orders, prefills checkout, and lists new orders", async ({
  browser,
}) => {
  const context = await browser.newContext({ storageState: customerState });
  const page = await context.newPage();

  // Prior guest order with the exact same email must NOT appear in /account.
  await page.goto("/account");
  await expect(page.getByText("You haven't placed any orders yet.")).toBeVisible();
  await expect(page.getByText(guestOrderRef)).toHaveCount(0);

  // Checkout prefills name and email from the signed-in account.
  await seedCart(page, [{ product_id: productId, quantity: 1 }]);
  await page.goto("/checkout");
  await expect(page.getByLabel("Email")).toHaveValue(CUSTOMER.email);
  await expect(page.getByLabel("Full name")).toHaveValue(CUSTOMER.name);

  await page.getByLabel("Phone").fill("07700 900888");
  await page.getByLabel("Address line 1").fill(TEST_CUSTOMER.line1);
  await page.getByLabel("Town or city").fill(TEST_CUSTOMER.city);
  await page.getByLabel("Postcode").fill(TEST_CUSTOMER.postcode);
  await page.getByLabel("Card number").fill(TEST_CUSTOMER.cardNumber);
  await page.getByLabel("Expiry").fill(TEST_CUSTOMER.cardExpiry);
  await page.getByLabel("Security code").fill(TEST_CUSTOMER.cardSecurityCode);
  await page.getByRole("button", { name: /^Pay £/ }).click();
  await expect(page).toHaveURL(/\/orders\/[a-f0-9]+$/);
  const placedRef = (await page.getByText(/CL-\d{5,}/).first().innerText()).match(/CL-\d{5,}/)![0];

  // The newly placed order appears in /account and links back to /orders/[token].
  await page.goto("/account");
  await expect(page.getByRole("link", { name: placedRef })).toBeVisible();
  await expect(page.getByText(guestOrderRef)).toHaveCount(0);
  await page.getByRole("link", { name: placedRef }).click();
  await expect(page).toHaveURL(/\/orders\/[a-f0-9]+$/);

  // Subsequent checkout in a fresh tab also prefills the saved phone number from GET /me/orders?limit=0.
  const page2 = await context.newPage();
  await seedCart(page2, [{ product_id: productId, quantity: 1 }]);
  await page2.goto("/checkout");
  await expect(page2.getByLabel("Phone")).toHaveValue("07700 900888");

  await context.close();
});

test("admin can access both /admin and /account and place orders on the storefront", async ({
  browser,
}) => {
  const context = await browser.newContext({ storageState: adminState });
  const page = await context.newPage();

  await page.goto("/admin");
  await expect(page.getByText("Live orders")).toBeVisible();

  await page.goto("/account");
  await expect(page.getByRole("link", { name: "Admin dashboard" })).toBeVisible();
  await expect(page.getByText(ADMIN.username)).toBeVisible();

  await seedCart(page, [{ product_id: productId, quantity: 1 }]);
  await page.goto("/checkout");
  await page.getByLabel("Phone").fill("07700 900111");
  await page.getByLabel("Address line 1").fill(TEST_CUSTOMER.line1);
  await page.getByLabel("Town or city").fill(TEST_CUSTOMER.city);
  await page.getByLabel("Postcode").fill(TEST_CUSTOMER.postcode);
  await page.getByLabel("Card number").fill(TEST_CUSTOMER.cardNumber);
  await page.getByLabel("Expiry").fill(TEST_CUSTOMER.cardExpiry);
  await page.getByLabel("Security code").fill(TEST_CUSTOMER.cardSecurityCode);
  await page.getByRole("button", { name: /^Pay £/ }).click();
  await expect(page).toHaveURL(/\/orders\/[a-f0-9]+$/);
  const adminOrderRef = (await page.getByText(/CL-\d{5,}/).first().innerText()).match(/CL-\d{5,}/)![0];

  await page.goto("/account");
  await expect(page.getByRole("link", { name: adminOrderRef })).toBeVisible();

  await context.close();
});
