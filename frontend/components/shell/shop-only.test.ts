import { describe, expect, it } from "vitest";

import { isAdminPath } from "./shop-only";

describe("isAdminPath", () => {
  it("is true for /admin and everything under it", () => {
    expect(isAdminPath("/admin")).toBe(true);
    expect(isAdminPath("/admin/sign-in")).toBe(true);
    expect(isAdminPath("/admin/orders/1")).toBe(true);
  });

  it("is false for other paths and for no path", () => {
    expect(isAdminPath("/administrator")).toBe(false);
    expect(isAdminPath("/")).toBe(false);
    expect(isAdminPath("/p/keyboard")).toBe(false);
    expect(isAdminPath(null)).toBe(false);
  });
});
