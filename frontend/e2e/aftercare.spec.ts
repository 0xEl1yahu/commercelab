import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { formatGBP } from "../lib/money";
import type { Order } from "../lib/types";
import {
  ADMIN, allProducts, apiUrl, createAdmin, placeOrderViaApi, resetDatabase, SPOTLIGHT_SKU,
} from "./support";

function openDecisionWindow(requestId: number) {
  const database = process.env.E2E_DATABASE_URL ?? "postgresql://localhost/commercelab_e2e";
  if (!new URL(database).pathname.endsWith("_e2e")) throw new Error("Expected a disposable e2e database");
  execFileSync("psql", ["-X", database, "-v", "ON_ERROR_STOP=1", "-v", `request_id=${requestId}`], {
    input: "UPDATE order_requests SET created_at = now() - interval '31 minutes', "
      + "undo_until = now() - interval '1 minute' WHERE id = :'request_id'::bigint;",
  });
}

function seededRequestToken(state: "declined" | "failed"): string {
  const database = process.env.E2E_DATABASE_URL ?? "postgresql://localhost/commercelab_e2e";
  if (!new URL(database).pathname.endsWith("_e2e")) throw new Error("Expected a disposable e2e database");
  const tokens = execFileSync("psql", [database, "-XAt", "-v", "ON_ERROR_STOP=1"], {
    input: "SELECT o.public_token FROM orders o JOIN order_requests q ON q.order_id = o.id "
      + "LEFT JOIN refunds r ON r.request_id = q.id WHERE "
      + (state === "declined" ? "q.status = 'declined'" : "r.status = 'failed'")
      + " ORDER BY q.id LIMIT 1;",
    encoding: "utf8",
  }).trim();
  expect(tokens).toMatch(/^[a-f0-9]{32}$/);
  return tokens;
}

async function capture(page: Page, name: string) {
  const target = process.env.AFTERCARE_SCREENSHOT_DIR;
  if (!target) return;
  mkdirSync(target, { recursive: true });
  const viewport = page.viewportSize();
  await page.screenshot({ path: path.join(target, `2026-12-11-aftercare-${name}-desktop.png`), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: path.join(target, `2026-12-11-aftercare-${name}-phone.png`), fullPage: true });
  if (viewport) await page.setViewportSize(viewport);
}

async function signInForAftercare(page: Page) {
  await page.goto("/admin/sign-in");
  await page.getByLabel("Username").fill(ADMIN.username);
  await page.getByLabel("Password").fill(ADMIN.password);
  const attempt = () => Promise.all([
    page.waitForResponse((response) => new URL(response.url()).pathname.endsWith("/sign-in/username")),
    page.getByRole("button", { name: "Sign in" }).click(),
  ]);
  const [first] = await attempt();
  if (first.status() === 429) {
    const retryAfter = Number(first.headers()["x-retry-after"] || "10");
    await new Promise<void>((resolve) => setTimeout(resolve, (retryAfter + 1) * 1000));
    const [second] = await attempt();
    expect(second.ok()).toBe(true);
  } else {
    expect(first.ok()).toBe(true);
  }
  await expect(page).toHaveURL(/\/admin(\?.*)?$/);
}

test.beforeAll(() => {
  resetDatabase();
  createAdmin();
});

test("customer undo, staff cancellation, fulfilment and partial refund", async ({ browser, page, request }) => {
  test.setTimeout(90_000);
  const staff = await browser.newContext();
  try {
    const admin = await staff.newPage();
    await signInForAftercare(admin);
    await expect(admin.getByRole("heading", { name: "Requests", exact: true })).toBeVisible();
    await capture(admin, "dashboard");
    const product = (await allProducts(request)).find((row) => row.sku === SPOTLIGHT_SKU)!;
    const place = () => placeOrderViaApi(request, [{ product_id: product.id, quantity: 1 }]);
    const first = await place();
    const readOrder = async (token: string) => {
      const response = await request.get(apiUrl(`/orders/${token}`));
      expect(response.ok()).toBe(true);
      return (await response.json()) as Order;
    };
    const askToCancel = async () => {
      await page.getByRole("button", { name: "Ask to cancel" }).click();
      await page.getByRole("button", { name: "Send cancellation request" }).click();
      await expect(page.getByRole("heading", { name: "Cancellation requested" })).toBeVisible();
    };

    await page.goto(`/orders/${first.token}`);
    await capture(page, "paid");
    await askToCancel();
    await capture(page, "undo");
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    await expect(page.getByText("Cancellation request withdrawn")).toBeVisible();
    await capture(page, "withdrawn");
    await askToCancel();

    await admin.getByLabel("Order reference").fill(first.reference);
    await admin.getByRole("button", { name: "Find order" }).click();
    await expect(admin.getByRole("heading", { name: first.reference })).toBeVisible();
    await expect(admin.getByRole("button", { name: "Mark as sent" })).toBeDisabled();
    const refundInFull = admin.getByRole("button", { name: `Approve and refund ${formatGBP(first.total)}` });
    await expect(refundInFull).toBeDisabled();
    await expect(admin.getByRole("progressbar", { name: "Cooling-off time remaining" })).toBeVisible();
    await capture(admin, "staff-cooling-off");
    const openCancellation = (await readOrder(first.token)).requests.find((r) => r.status === "open")!;
    openDecisionWindow(openCancellation.id);
    await page.reload();
    await expect(page.getByText(/The undo window has closed/)).toBeVisible();
    await capture(page, "waiting");
    await admin.reload();
    await capture(admin, "staff-ready");
    await admin.getByLabel("Note to customer (optional)").fill("Your order has been cancelled.");
    await refundInFull.click();
    await expect(admin.getByText(/· Refunded/)).toBeVisible();
    await expect(admin.getByText(`Customer request #${openCancellation.id}, approved by ${ADMIN.username}`)).toBeVisible();
    await page.reload();
    await expect(page.getByText("Your order has been cancelled.")).toBeVisible();
    await expect(page.getByText(/refunded to your card/)).toBeVisible();
    await capture(page, "cancelled-refunded");

    const second = await place();
    await admin.goto(`/admin/orders/${second.reference}`);
    await admin.getByRole("button", { name: "Mark as sent" }).click();
    await expect(admin.getByText(/^Sent ·/)).toBeVisible();
    await page.goto(`/orders/${second.token}`);
    await expect(page.getByText(/Your order is on its way/)).toBeVisible();
    await capture(page, "refund-request");
    await page.getByLabel("What happened?").fill("A small part arrived damaged.");
    await page.getByRole("button", { name: "Send refund request" }).click();
    await expect(page.getByRole("heading", { name: "Refund requested" })).toBeVisible();
    const openRefund = (await readOrder(second.token)).requests.find((r) => r.status === "open")!;
    openDecisionWindow(openRefund.id);
    await admin.reload();
    await admin.getByLabel("Refund amount (£)").fill("1.00");
    await admin.getByRole("button", { name: "Approve and refund £1.00" }).click();
    await expect(admin.getByText("£1.00 · Refunded")).toBeVisible();
    await page.reload();
    await expect(page.getByText("£1.00 refunded to your card.")).toBeVisible();
    await capture(page, "partial-refund");

    await page.goto(`/orders/${seededRequestToken("declined")}`);
    await expect(page.getByText("Refund request declined")).toBeVisible();
    await capture(page, "declined");

    await page.goto(`/orders/${seededRequestToken("failed")}`);
    await expect(page.getByText(/Your .* refund needs attention/)).toBeVisible();
    await capture(page, "refund-needs-attention");

    await admin.goto("/admin");
    await admin.getByRole("link", { name: /Refund needs attention/ }).first().click();
    await admin.getByRole("button", { name: "Retry refund" }).click();
    await expect(admin.getByText(/· Refunded/)).toBeVisible();
  } finally {
    await staff.close();
  }
});
