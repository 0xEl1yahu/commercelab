import { expect, test } from "vitest";
import type { CartQuote } from "@/lib/types";
import { compactSummary } from "./compact-summary";

const quote: CartQuote = {
  total: "10.00", subtotal: "10.00", delivery: "0.00", vat_included: "1.67", removed: [],
  lines: [{ product: { id: 1, sku: "K", name: "Keyboard", slug: "keyboard", brand: "",
    category: "keyboards", price: "5.00", stock_status: "low_stock", stock_left: 2, image: null },
    requested: 2, quantity: 2, limited: false, line_total: "10.00" }],
};

test("compact header follows the quoted bag or the locked request", () => {
  expect(compactSummary(null)).toEqual({ units: null, total: null });
  expect(compactSummary({ ...quote, lines: [], total: "0.00" })).toEqual({ units: 0, total: "0.00" });
  expect(compactSummary({ ...quote, lines: [{ ...quote.lines[0], requested: 3 }] }).units).toBe(2);
  expect(compactSummary(quote, [{ product_id: 1, quantity: 3 }])).toEqual({ units: 3, total: null });
  expect(compactSummary(quote, [{ product_id: 1, quantity: 2 }])).toEqual({ units: 2, total: "10.00" });
});
