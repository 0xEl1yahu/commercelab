import type { Metadata } from "next";

import { Dashboard } from "@/components/admin/dashboard";
import { adminGet, requireSession } from "@/lib/admin-api";
import { parseAdminParams, toDashboardQuery } from "@/lib/admin-params";
import { apiGet } from "@/lib/api";
import type { RawSearchParams } from "@/lib/listing-params";
import type { Category, Dashboard as DashboardData } from "@/lib/types";

export const metadata: Metadata = { title: "Dashboard" };
export const dynamic = "force-dynamic";

/**
 * The admin dashboard. The URL holds the filter (?category=<slug>&range=<range>); a
 * hand-typed value the shop doesn't know falls back to All and the last 30 days. The
 * first snapshot is rendered here; the client keeps it live from then on.
 */
export default async function AdminPage({ searchParams }: { searchParams: Promise<RawSearchParams> }) {
  const session = await requireSession();
  const [search, categories] = await Promise.all([searchParams, apiGet<Category[]>("/categories")]);
  const params = parseAdminParams(
    search,
    categories.map((c) => c.slug),
  );
  const initial = await adminGet<DashboardData>("/admin/dashboard", {
    category: params.category ?? undefined,
    range: params.range,
  });
  const { user } = session;
  const username = user.displayUsername || user.username || user.name;

  return <Dashboard initial={initial} query={toDashboardQuery(params)} username={username} />;
}
