import type { Metadata } from "next";
import Link from "next/link";

import { AdminHeader } from "@/components/admin/admin-header";
import { ForecastChart } from "@/components/admin/forecast-chart";
import { adminGet, requireAdminSession } from "@/lib/admin-api";
import { formatGBP } from "@/lib/money";
import type { Insights } from "@/lib/types";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Insights", robots: { index: false } };
export const dynamic = "force-dynamic";

const SEGMENT_BAR_CLASS: Record<string, string> = {
  Champions: "bg-ok",
  Loyal: "bg-accent",
  "New / Promising": "bg-ink",
  "At Risk": "bg-low",
  "Hibernating / One-time": "bg-line",
};

function parseHorizon(raw: string | string[] | undefined): 14 | 30 {
  const value = Array.isArray(raw) ? raw[0] : raw;
  return value === "30" ? 30 : 14;
}

export default async function AdminInsightsPage({
  searchParams,
}: {
  searchParams: Promise<{ horizon?: string | string[] }>;
}) {
  const session = await requireAdminSession("/admin/insights");
  const { horizon: rawHorizon } = await searchParams;
  const horizon = parseHorizon(rawHorizon);
  const insights = await adminGet<Insights>(
    "/admin/insights",
    { horizon: String(horizon) },
    "/admin/insights",
  );
  const { user } = session;
  const username = user.displayUsername || user.username || user.name;
  const { forecast, supply_chain: supply, rfm, basket_affinity: affinity } = insights;

  return (
    <div className="min-h-screen bg-surface pb-16">
      <AdminHeader username={username} />

      <div className="shop-container pt-8">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="headline text-title-1 text-ink">Insights &amp; Supply Chain</h1>
            <p className="mt-1 text-callout text-ink-2">
              Demand projections, lead-time reorder priorities, customer segments, and bundle affinities.
            </p>
          </div>
          <nav aria-label="Forecast horizon" className="inline-flex rounded-pill border border-line bg-white p-1">
            {([14, 30] as const).map((days) => {
              const active = horizon === days;
              return (
                <Link
                  key={days}
                  href={`/admin/insights?horizon=${days}`}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "rounded-pill px-3.5 py-1 text-footnote font-medium transition-colors",
                    active ? "bg-ink text-white" : "text-ink-2 hover:text-ink",
                  )}
                >
                  {days} days
                </Link>
              );
            })}
          </nav>
        </header>

        {/* Headline KPI strip */}
        <section
          aria-label="Supply chain and forecast summary"
          className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4"
        >
          <div className="rounded-panel border border-line bg-white p-5">
            <p className="text-footnote text-muted">Projected revenue ({horizon}d)</p>
            <p className="mt-1 text-title-2 font-semibold tabular-nums text-ink">
              {formatGBP(forecast.projected_revenue)}
            </p>
            <p className="mt-1 text-caption text-ink-2 tabular-nums">
              {forecast.projected_orders} orders · {forecast.demand_multiplier}× vs 28d pace
            </p>
          </div>

          <div className="rounded-panel border border-line bg-white p-5">
            <p className="text-footnote text-muted">Forecast stock coverage</p>
            <p className="mt-1 text-title-2 font-semibold tabular-nums text-ink">
              {supply.forecast_coverage_percent}%
            </p>
            <p className="mt-1 text-caption text-ink-2 tabular-nums">
              {supply.stockout_before_arrival_count} SKUs stock out before arrival
            </p>
          </div>

          <div className="rounded-panel border border-line bg-white p-5">
            <p className="text-footnote text-muted">Order more ({supply.restock_sku_count} SKUs)</p>
            <p className="mt-1 text-title-2 font-semibold tabular-nums text-ink">
              {formatGBP(supply.total_reorder_cost)}
            </p>
            <p className="mt-1 text-caption text-danger tabular-nums">
              {formatGBP(supply.total_profit_at_risk)} profit at risk ({horizon}d)
            </p>
          </div>

          <div className="rounded-panel border border-line bg-white p-5">
            <p className="text-footnote text-muted">Order less ({supply.overstock_sku_count} SKUs)</p>
            <p className="mt-1 text-title-2 font-semibold tabular-nums text-ink">
              {formatGBP(supply.total_tied_up_cost)}
            </p>
            <p className="mt-1 text-caption text-ink-2">
              Tied-up cost in slow or overstocked lines
            </p>
          </div>
        </section>

        {/* Demand Forecast */}
        <section className="mt-6 rounded-panel border border-line bg-white p-6">
          <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-title-3 font-semibold text-ink">
              Demand forecast ({horizon} days)
            </h2>
            <p className="text-caption text-muted">
              Trained on {forecast.training_days} full days (OLS trend + weekday seasonality)
            </p>
          </div>
          <ForecastChart forecast={forecast} />
        </section>

        {/* Supply Chain: Order More & Order Less */}
        <section className="mt-6 grid gap-6 xl:grid-cols-2">
          <div className="rounded-panel border border-line bg-white p-6">
            <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-title-3 font-semibold text-ink">Order more — restock priority</h2>
              <span className="text-caption text-muted">Cover &lt; lead time + 7d buffer</span>
            </div>
            {supply.order_more.length === 0 ? (
              <p className="py-6 text-callout text-muted">
                No active SKUs are below their lead-time reorder threshold.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-footnote">
                  <thead className="border-b border-line text-caption text-muted">
                    <tr>
                      <th className="pb-2 pr-3 font-medium">Product</th>
                      <th className="pb-2 pr-3 font-medium">Status</th>
                      <th className="pb-2 pr-3 text-right font-medium">Avail / Lead</th>
                      <th className="pb-2 pr-3 text-right font-medium">{horizon}d cov.</th>
                      <th className="pb-2 pr-3 text-right font-medium">Margin</th>
                      <th className="pb-2 pr-3 text-right font-medium">Order qty</th>
                      <th className="pb-2 text-right font-medium">Profit at risk</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {supply.order_more.map((row) => (
                      <tr key={row.sku}>
                        <td className="py-2.5 pr-3">
                          <Link
                            href={`/p/${row.slug}`}
                            className="font-medium text-ink underline-offset-4 hover:underline"
                          >
                            {row.name}
                          </Link>
                          <p className="text-caption text-muted">{row.sku}</p>
                        </td>
                        <td className="py-2.5 pr-3 whitespace-nowrap">
                          <span
                            className={cn(
                              "inline-flex rounded-pill px-2 py-0.5 text-caption font-medium",
                              row.urgency === "stockout_before_arrival"
                                ? "bg-danger/10 text-danger"
                                : "bg-low/10 text-low",
                            )}
                          >
                            {row.urgency === "stockout_before_arrival"
                              ? "Before arrival"
                              : "Order now"}
                          </span>
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums whitespace-nowrap text-ink-2">
                          {row.available} · {row.lead_time_days}d
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                          {row.horizon_coverage_percent}%
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                          {row.margin_percent}%
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums whitespace-nowrap">
                          <span className="font-medium text-ink">+{row.suggested_reorder_qty}</span>
                          <p className="text-caption text-muted">
                            {formatGBP(row.estimated_reorder_cost)}
                          </p>
                        </td>
                        <td className="py-2.5 text-right font-medium tabular-nums text-danger">
                          {formatGBP(row.profit_at_risk)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="mt-3 text-caption text-muted">{supply.scaling_note}</p>
          </div>

          <div className="rounded-panel border border-line bg-white p-6">
            <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-title-3 font-semibold text-ink">Order less — overstock &amp; slow lines</h2>
              <span className="text-caption text-muted">&gt;90d cover or idle stock</span>
            </div>
            {supply.order_less.length === 0 ? (
              <p className="py-6 text-callout text-muted">
                No overstocked or slow-moving SKUs right now.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-footnote">
                  <thead className="border-b border-line text-caption text-muted">
                    <tr>
                      <th className="pb-2 pr-3 font-medium">Product</th>
                      <th className="pb-2 pr-3 text-right font-medium">Available</th>
                      <th className="pb-2 pr-3 text-right font-medium">Daily pace</th>
                      <th className="pb-2 pr-3 text-right font-medium">Cover</th>
                      <th className="pb-2 pr-3 text-right font-medium">Margin</th>
                      <th className="pb-2 text-right font-medium">Tied-up cost</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {supply.order_less.map((row) => (
                      <tr key={row.sku}>
                        <td className="py-2.5 pr-3">
                          <Link
                            href={`/p/${row.slug}`}
                            className="font-medium text-ink underline-offset-4 hover:underline"
                          >
                            {row.name}
                          </Link>
                          <p className="text-caption text-muted">{row.sku}</p>
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                          {row.available}
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                          {row.daily_velocity}/d
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                          {row.days_of_cover === null ? "No 28d sales" : `${row.days_of_cover}d`}
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                          {row.margin_percent}%
                        </td>
                        <td className="py-2.5 text-right font-medium tabular-nums text-ink">
                          {formatGBP(row.tied_up_cost)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>

        {/* RFM Segments & Basket Affinity */}
        <section className="mt-6 grid gap-6 xl:grid-cols-2">
          <div className="rounded-panel border border-line bg-white p-6">
            <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-title-3 font-semibold text-ink">Customer segments (RFM)</h2>
              <span className="text-caption text-muted tabular-nums">
                {rfm.total_customers} paid customers
              </span>
            </div>

            {rfm.total_customers > 0 && (
              <div
                aria-label="Revenue share by segment"
                className="mb-4 flex h-2.5 w-full overflow-hidden rounded-pill bg-surface"
              >
                {rfm.segments.map((seg) =>
                  seg.revenue_share_percent > 0 ? (
                    <div
                      key={seg.segment}
                      style={{ width: `${seg.revenue_share_percent}%` }}
                      title={`${seg.segment}: ${seg.revenue_share_percent}% of revenue`}
                      className={cn("h-full", SEGMENT_BAR_CLASS[seg.segment] ?? "bg-line")}
                    />
                  ) : null,
                )}
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full text-left text-footnote">
                <thead className="border-b border-line text-caption text-muted">
                  <tr>
                    <th className="pb-2 pr-3 font-medium">Segment</th>
                    <th className="pb-2 pr-3 text-right font-medium">Customers</th>
                    <th className="pb-2 pr-3 text-right font-medium">Revenue</th>
                    <th className="pb-2 pr-3 text-right font-medium">AOV</th>
                    <th className="pb-2 text-right font-medium">Median recency</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {rfm.segments.map((seg) => (
                    <tr key={seg.segment}>
                      <td className="py-2.5 pr-3 font-medium text-ink">
                        <span className="inline-flex items-center gap-2">
                          <span
                            aria-hidden="true"
                            className={cn(
                              "size-2 rounded-full",
                              SEGMENT_BAR_CLASS[seg.segment] ?? "bg-line",
                            )}
                          />
                          {seg.segment}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                        {seg.customer_count} ({seg.customer_share_percent}%)
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-ink">
                        {formatGBP(seg.revenue)} ({seg.revenue_share_percent}%)
                      </td>
                      <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                        {formatGBP(seg.avg_order_value)}
                      </td>
                      <td className="py-2.5 text-right tabular-nums text-ink-2">
                        {seg.median_recency_days === null ? "—" : `${seg.median_recency_days}d`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-3 text-caption text-muted">{rfm.revenue_basis_note}</p>
          </div>

          <div className="rounded-panel border border-line bg-white p-6">
            <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-title-3 font-semibold text-ink">Basket affinity — bought together</h2>
              <span className="text-caption text-muted">Ranked by lift (≥1.2×, ≥5 co-orders)</span>
            </div>
            {affinity.length === 0 ? (
              <p className="py-6 text-callout text-muted">
                Not enough multi-item orders yet to surface affinity pairs.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-footnote">
                  <thead className="border-b border-line text-caption text-muted">
                    <tr>
                      <th className="pb-2 pr-3 font-medium">Anchor → Companion</th>
                      <th className="pb-2 pr-3 text-right font-medium">Co-orders</th>
                      <th className="pb-2 pr-3 text-right font-medium">Confidence</th>
                      <th className="pb-2 text-right font-medium">Lift</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {affinity.map((pair) => (
                      <tr key={`${pair.anchor_sku}-${pair.companion_sku}`}>
                        <td className="py-2.5 pr-3">
                          <Link
                            href={`/p/${pair.anchor_slug}`}
                            className="font-medium text-ink underline-offset-4 hover:underline"
                          >
                            {pair.anchor_name}
                          </Link>
                          <span className="mx-1.5 text-muted">→</span>
                          <Link
                            href={`/p/${pair.companion_slug}`}
                            className="text-ink-2 underline-offset-4 hover:text-ink hover:underline"
                          >
                            {pair.companion_name}
                          </Link>
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                          {pair.co_orders}
                        </td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-ink-2">
                          {pair.confidence_percent}%
                        </td>
                        <td className="py-2.5 text-right">
                          <span className="inline-flex rounded-pill bg-ok/10 px-2 py-0.5 text-caption font-semibold tabular-nums text-ok">
                            {pair.lift}×
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
