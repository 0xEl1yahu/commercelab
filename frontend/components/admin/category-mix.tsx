import Link from "next/link";

import { adminHref, type Range } from "@/lib/admin-params";
import { formatWholeGBP, isZeroAmount } from "@/lib/admin-format";
import type { CategoryShare } from "@/lib/types";
import { cn } from "@/lib/utils";

import { EmptyState, Panel } from "./panel";

/**
 * Revenue per category in the window, largest first. Bars are scaled to the largest
 * category (laptops take about 40% of revenue, so a share-of-total scale would leave
 * the small ones as slivers). With a filter, the chosen one is highlighted and the
 * others stay visible. Each row is a link that filters to it (or back to All).
 */
export function CategoryMix({ categories, range }: { categories: CategoryShare[]; range: Range }) {
  const filtered = categories.some((c) => c.selected);
  // Bar lengths only: drawing, not a figure. The amounts shown are the API's strings.
  const rows = categories
    .map((c) => ({ ...c, size: Number(c.revenue) }))
    .sort((a, b) => b.size - a.size || a.title.localeCompare(b.title));
  const largest = rows[0]?.size ?? 0;

  return (
    <Panel title="Revenue by category">
      {rows.every((c) => isZeroAmount(c.revenue)) ? (
        <EmptyState />
      ) : (
        <ul className="-my-1 flex flex-col">
          {rows.map((c) => (
            <li key={c.slug}>
              <Link
                href={adminHref({ category: c.selected ? null : c.slug, range })}
                scroll={false}
                aria-current={c.selected ? "page" : undefined}
                className="group -mx-2 block rounded-lg px-2 py-1 outline-none hover:bg-surface focus-visible:ring-3 focus-visible:ring-ring/40"
              >
                <span className="flex items-baseline justify-between gap-3 text-caption">
                  <span className={cn("truncate", c.selected ? "font-semibold text-ink" : "text-ink-2")}>
                    {c.title}
                  </span>
                  <span className={cn("tabular-nums", c.selected ? "font-semibold text-ink" : "text-ink-2")}>
                    {formatWholeGBP(c.revenue)}
                  </span>
                </span>
                <span aria-hidden="true" className="mt-1 block h-1.5 overflow-hidden rounded-full bg-surface group-hover:bg-white">
                  <span
                    className={cn(
                      "block h-full rounded-full transition-[width] duration-500",
                      !filtered || c.selected ? "bg-accent" : "bg-accent/25",
                    )}
                    style={{ width: `${largest > 0 ? (c.size / largest) * 100 : 0}%` }}
                  />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
