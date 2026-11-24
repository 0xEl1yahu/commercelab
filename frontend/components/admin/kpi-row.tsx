import { COMPARED_WITH, type Range } from "@/lib/admin-params";
import { formatChange, formatPercent, formatWholeGBP, type Tone } from "@/lib/admin-format";
import { formatGBP } from "@/lib/money";
import type { Dashboard } from "@/lib/types";
import { cn } from "@/lib/utils";

type Props = {
  headline: Dashboard["headline"];
  range: Range;
  /** The filtered category's title, or null for all. */
  categoryTitle: string | null;
};

const TONE: Record<Tone, string> = { up: "text-ok", down: "text-danger", flat: "text-muted" };

/** The four headline figures, each with its change against the previous window. */
export function KpiRow({ headline, range, categoryTitle }: Props) {
  const { revenue, revenue_ex_vat, orders, average_order, margin_percent } = headline;
  return (
    <section aria-label="Headline figures" className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <Kpi
        label="Revenue"
        value={formatWholeGBP(revenue.current)}
        note={`${formatWholeGBP(revenue_ex_vat)} ex VAT`}
        change={formatChange(revenue.change_percent, "percent")}
        range={range}
      />
      <Kpi
        label="Orders"
        value={orders.current.toLocaleString("en-GB")}
        change={formatChange(orders.change_percent, "percent")}
        range={range}
      />
      <Kpi
        label={categoryTitle ? `Average spend on ${categoryTitle} per order` : "Average order"}
        value={formatGBP(average_order.current)}
        change={formatChange(average_order.change_percent, "percent")}
        range={range}
      />
      <Kpi
        label="Gross margin"
        value={formatPercent(margin_percent.current)}
        change={formatChange(margin_percent.change_points, "points")}
        range={range}
      />
    </section>
  );
}

function Kpi({
  label,
  value,
  note,
  change,
  range,
}: {
  label: string;
  value: string;
  note?: string;
  change: { text: string; tone: Tone };
  range: Range;
}) {
  return (
    <div className="flex min-w-0 flex-col rounded-tile bg-surface px-4 py-3.5 md:px-5 md:py-4">
      <p className="text-footnote text-muted">{label}</p>
      <p className="mt-1 text-title-3 font-semibold tracking-tight text-ink tabular-nums">{value}</p>
      {note ? <p className="text-caption text-muted tabular-nums">{note}</p> : null}
      <p className="mt-auto pt-1.5 text-caption">
        <span className={cn("font-medium tabular-nums", TONE[change.tone])}>{change.text}</span>{" "}
        <span className="text-muted max-md:block">{COMPARED_WITH[range]}</span>
      </p>
    </div>
  );
}
