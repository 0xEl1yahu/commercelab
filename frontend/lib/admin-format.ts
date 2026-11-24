// Display only, for the admin dashboard. Every figure arrives from the API as a
// string, already computed in Python; these functions format those strings and
// never do arithmetic on money. Times are shown in the shop's time zone.

const MINUS = "−";
const DASH = "—";
const ZONE = "Europe/London";

const ZERO = /^-?0+(\.0+)?$/;

/** True for "0", "0.00" and "-0.0": decided from the string, not by converting it. */
export function isZeroAmount(amount: string): boolean {
  return ZERO.test(amount);
}

export type Tone = "up" | "down" | "flat";

/** "+4.0%", "−4.9%", "+0.3 pts"; "—" when there is nothing to compare with. */
export function formatChange(
  change: string | null,
  unit: "percent" | "points",
): { text: string; tone: Tone } {
  if (change === null) return { text: DASH, tone: "flat" };
  const suffix = unit === "percent" ? "%" : " pts";
  const magnitude = change.replace(/^[-+]/, "");
  if (ZERO.test(change)) return { text: `${magnitude}${suffix}`, tone: "flat" };
  return change.startsWith("-")
    ? { text: `${MINUS}${magnitude}${suffix}`, tone: "down" }
    : { text: `+${magnitude}${suffix}`, tone: "up" };
}

/** "53.2%", or "—" when undefined (no revenue, no attempts). */
export function formatPercent(value: string | null): string {
  return value === null ? DASH : `${value}%`;
}

const WHOLE_GBP = new Intl.NumberFormat("en-GB", {
  style: "currency",
  currency: "GBP",
  maximumFractionDigits: 0,
});

/** "£27,451": a headline figure in whole pounds, formatted from the API's string. */
export function formatWholeGBP(amount: string): string {
  return WHOLE_GBP.format(amount as Intl.StringNumericLiteral);
}

const DAY_TIME = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: ZONE,
});

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** "just now", "2 min ago", "3 h ago", then "24 Nov, 14:05" (London time). */
export function formatRelative(iso: string, now: Date): string {
  const at = new Date(iso);
  const age = now.getTime() - at.getTime();
  if (age < MINUTE) return "just now";
  if (age < HOUR) return `${Math.floor(age / MINUTE)} min ago`;
  if (age < DAY) return `${Math.floor(age / HOUR)} h ago`;
  return DAY_TIME.format(at);
}

/** How long ago the figures were refreshed, for the header: "just now", "12s ago", "3 min ago". */
export function formatAge(ms: number): string {
  if (ms < 1_000) return "just now";
  if (ms < MINUTE) return `${Math.floor(ms / 1_000)}s ago`;
  if (ms < HOUR) return `${Math.floor(ms / MINUTE)} min ago`;
  return `${Math.floor(ms / HOUR)} h ago`;
}

const DAY_LABEL = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "numeric",
  month: "short",
  timeZone: ZONE,
});
const SHORT_DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: ZONE });
const HOUR_LABEL = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: ZONE,
});

/** A chart point's label: "Tue 24 Nov", or "14:00" for an hour. */
export function formatPointLabel(iso: string, unit: "hour" | "day"): string {
  return (unit === "hour" ? HOUR_LABEL : DAY_LABEL).format(new Date(iso));
}

/** An axis tick: "24 Nov", or "14:00" for an hour. */
export function formatAxisLabel(iso: string, unit: "hour" | "day"): string {
  return (unit === "hour" ? HOUR_LABEL : SHORT_DAY).format(new Date(iso));
}
