// The dashboard's URL state: /admin?category=<slug>&range=<range>.
//
// A hand-typed or stale URL falls back to All and the last 30 days instead of an
// error page; the API itself still answers 422 to unknown values. Pure, so it is safe
// to import from both Server and Client Components.

import type { DashboardRange } from "./types";

export type Range = DashboardRange;

export type AdminParams = { category: string | null; range: Range };

export const DEFAULT_RANGE: Range = "30d";

export const RANGES: readonly Range[] = ["today", "7d", "30d", "90d", "ytd"];

export const RANGE_LABELS: Record<Range, string> = {
  today: "Today",
  "7d": "Last 7 days",
  "30d": "Last 30 days",
  "90d": "Last 90 days",
  ytd: "Year to date",
};

/** What each range is compared with (the API's previous window). */
export const COMPARED_WITH: Record<Range, string> = {
  today: "vs same time yesterday",
  "7d": "vs previous 7 days",
  "30d": "vs previous 30 days",
  "90d": "vs previous 90 days",
  ytd: "vs previous period",
};

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function isRange(value: string | undefined): value is Range {
  return (RANGES as readonly string[]).includes(value ?? "");
}

export function parseAdminParams(
  search: Record<string, string | string[] | undefined>,
  categories: string[],
): AdminParams {
  const category = first(search.category);
  const range = first(search.range);
  return {
    category: category !== undefined && categories.includes(category) ? category : null,
    range: isRange(range) ? range : DEFAULT_RANGE,
  };
}

/** The query for /api/admin/dashboard: always explicit, so a refetch asks for what is shown. */
export function toDashboardQuery({ category, range }: AdminParams): string {
  const params = new URLSearchParams();
  if (category) params.set("category", category);
  params.set("range", range);
  return params.toString();
}

/** A link to the dashboard page, leaving the defaults out of the URL. */
export function adminHref({ category, range }: AdminParams): string {
  const params = new URLSearchParams();
  if (category) params.set("category", category);
  if (range !== DEFAULT_RANGE) params.set("range", range);
  const search = params.toString();
  return search ? `/admin?${search}` : "/admin";
}
