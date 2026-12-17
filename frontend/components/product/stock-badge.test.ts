import { describe, expect, test } from "vitest";

import { inBagLabel } from "./in-bag-badge";
import { stockLabel } from "./stock-badge";

describe("stockLabel", () => {
  test("labels each band", () => {
    expect(stockLabel("in_stock", null)).toBe("In stock");
    expect(stockLabel("low_stock", 2)).toBe("Only 2 left");
    expect(stockLabel("out_of_stock", null)).toBe("Out of stock");
  });

  test("low stock without a count reads In stock", () => {
    expect(stockLabel("low_stock", null)).toBe("In stock");
    expect(stockLabel("low_stock", undefined)).toBe("In stock");
  });
});

describe("inBagLabel", () => {
  test("returns null when absent and labels single vs multiple quantities", () => {
    expect(inBagLabel(0)).toBeNull();
    expect(inBagLabel(-1)).toBeNull();
    expect(inBagLabel(1)).toBe("In bag");
    expect(inBagLabel(3)).toBe("In bag (3)");
  });
});
