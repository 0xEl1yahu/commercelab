import { describe, expect, test } from "vitest";

import { adminHref, parseAdminParams, toDashboardQuery } from "./admin-params";

const slugs = ["laptops", "monitors", "keyboards"];

describe("parseAdminParams", () => {
  test("a hand-typed bad URL falls back to All and 30 days", () => {
    expect(parseAdminParams({ category: "Monitors", range: "week" }, slugs)).toEqual({
      category: null,
      range: "30d",
    });
  });

  test("keeps a known category slug and range", () => {
    expect(parseAdminParams({ category: "monitors", range: "7d" }, slugs)).toEqual({
      category: "monitors",
      range: "7d",
    });
  });

  test("defaults when nothing is given", () => {
    expect(parseAdminParams({}, slugs)).toEqual({ category: null, range: "30d" });
  });

  test("takes the first of repeated parameters", () => {
    expect(parseAdminParams({ category: ["laptops", "monitors"], range: ["today", "ytd"] }, slugs)).toEqual({
      category: "laptops",
      range: "today",
    });
  });

  test("accepts every range the API knows", () => {
    for (const range of ["today", "7d", "30d", "90d", "ytd"]) {
      expect(parseAdminParams({ range }, slugs).range).toBe(range);
    }
  });
});

describe("URLs", () => {
  test("the dashboard query always names the range", () => {
    expect(toDashboardQuery({ category: null, range: "30d" })).toBe("range=30d");
    expect(toDashboardQuery({ category: "monitors", range: "7d" })).toBe("category=monitors&range=7d");
  });

  test("page links leave the defaults out", () => {
    expect(adminHref({ category: null, range: "30d" })).toBe("/admin");
    expect(adminHref({ category: "monitors", range: "30d" })).toBe("/admin?category=monitors");
    expect(adminHref({ category: null, range: "today" })).toBe("/admin?range=today");
  });
});
