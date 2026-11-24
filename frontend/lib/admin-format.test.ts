import { describe, expect, test } from "vitest";

import {
  formatAge,
  formatChange,
  formatPercent,
  formatRelative,
  formatWholeGBP,
  isZeroAmount,
} from "./admin-format";

describe("formatChange", () => {
  test("no comparison is a dash", () => {
    expect(formatChange(null, "percent")).toEqual({ text: "—", tone: "flat" });
  });

  test("a fall uses a real minus sign", () => {
    expect(formatChange("-4.9", "percent")).toEqual({ text: "−4.9%", tone: "down" });
  });

  test("a rise in points", () => {
    expect(formatChange("0.3", "points")).toEqual({ text: "+0.3 pts", tone: "up" });
  });

  test("zero is flat and unsigned, whichever sign it came with", () => {
    expect(formatChange("0.0", "percent")).toEqual({ text: "0.0%", tone: "flat" });
    expect(formatChange("-0.0", "points")).toEqual({ text: "0.0 pts", tone: "flat" });
  });
});

describe("formatRelative", () => {
  const now = new Date("2026-11-24T14:05:00Z");
  const ago = (ms: number) => new Date(now.getTime() - ms).toISOString();

  test("under a minute is just now", () => {
    expect(formatRelative(ago(30_000), now)).toBe("just now");
  });

  test("minutes, then hours", () => {
    expect(formatRelative(ago(2 * 60_000), now)).toBe("2 min ago");
    expect(formatRelative(ago(3 * 3_600_000), now)).toBe("3 h ago");
  });

  test("a day or more shows the London date and time", () => {
    expect(formatRelative("2026-11-22T14:05:00Z", now)).toBe("22 Nov, 14:05");
    expect(formatRelative("2026-07-01T09:30:00Z", now)).toBe("1 Jul, 10:30");
  });

  test("a time slightly in the future (clock skew) is just now", () => {
    expect(formatRelative(ago(-5_000), now)).toBe("just now");
  });
});

describe("formatAge", () => {
  test("seconds, then minutes", () => {
    expect(formatAge(400)).toBe("just now");
    expect(formatAge(12_400)).toBe("12s ago");
    expect(formatAge(3 * 60_000 + 5_000)).toBe("3 min ago");
  });
});

describe("display helpers", () => {
  test("whole pounds, formatted from the string", () => {
    expect(formatWholeGBP("27451.20")).toBe("£27,451");
    expect(formatWholeGBP("0.00")).toBe("£0");
  });

  test("percentages, or a dash when undefined", () => {
    expect(formatPercent("53.2")).toBe("53.2%");
    expect(formatPercent(null)).toBe("—");
  });

  test("zero amounts are recognised from the string", () => {
    expect(isZeroAmount("0.00")).toBe(true);
    expect(isZeroAmount("0")).toBe(true);
    expect(isZeroAmount("0.01")).toBe(false);
    expect(isZeroAmount("10.00")).toBe(false);
  });
});
