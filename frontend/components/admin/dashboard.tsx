"use client";

import type { Dashboard as DashboardData } from "@/lib/types";

import { AdminHeader } from "./admin-header";
import { CategoryMix } from "./category-mix";
import { FilterBar } from "./filter-bar";
import { KpiRow } from "./kpi-row";
import { LiveOrders } from "./live-orders";
import { PaymentsCard } from "./payments-card";
import { RequestsPanel } from "./requests-panel";
import { RevenueChart } from "./revenue-chart";
import { StockWatch } from "./stock-watch";
import { useLiveDashboard } from "./use-live-dashboard";

type Props = {
  /** The snapshot the server rendered with. */
  initial: DashboardData;
  /** Its query for /api/admin/dashboard, e.g. "category=monitors&range=7d". */
  query: string;
  username: string;
};

/**
 * Layout A: headline figures, the revenue chart beside the live order feed, then
 * category mix, stock to watch, and orders and payments. Every panel draws the same
 * snapshot, refreshed whenever the shop's data changes.
 */
export function Dashboard({ initial, query, username }: Props) {
  const { data, status, updatedAt } = useLiveDashboard(initial, query);
  const selected = data.categories.find((c) => c.selected) ?? null;

  return (
    <div className="flex flex-1 flex-col bg-white">
      <AdminHeader status={status} updatedAt={updatedAt} username={username} />
      <div className="shop-container pb-16">
        <h1 className="sr-only">
          Shop dashboard{selected ? `: ${selected.title}` : ""}
        </h1>
        <FilterBar categories={data.categories} category={data.category} range={data.range} />
        <KpiRow headline={data.headline} range={data.range} categoryTitle={selected?.title ?? null} />

        <div className="mt-3 grid gap-3 md:grid-cols-3">
          <RevenueChart
            className="md:col-span-2"
            series={data.series}
            unit={data.series_unit}
            windowStart={data.window_start}
            empty={data.headline.orders.current === 0}
          />
          <LiveOrders key={query} orders={data.latest_orders} />
        </div>

        <div className="mt-3"><RequestsPanel queue={data.requests} /></div>

        <div className="mt-3 grid gap-3 md:grid-cols-3">
          <CategoryMix categories={data.categories} range={data.range} />
          <StockWatch rows={data.stock} />
          <PaymentsCard payments={data.payments} />
        </div>
      </div>
    </div>
  );
}
