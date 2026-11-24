import Link from "next/link";

import type { StockRow } from "@/lib/types";
import { cn } from "@/lib/utils";

import { EmptyState, Panel } from "./panel";

function label(row: StockRow): string {
  if (row.status === "sold_out") return "Sold out";
  if (row.status === "low" || row.days_cover === null) return `${row.available} left`;
  if (row.days_cover < 1) return "Under a day left";
  return row.days_cover === 1 ? "~1 day left" : `~${row.days_cover} days left`;
}

/** Sold out, low (5 or fewer) or under 14 days of cover: worst first, up to six. */
export function StockWatch({ rows }: { rows: StockRow[] }) {
  return (
    <Panel title="Stock to watch">
      {rows.length === 0 ? (
        <EmptyState>Nothing sold out or running low.</EmptyState>
      ) : (
        <ul className="flex flex-col">
          {rows.map((row) => {
            const soldOut = row.status === "sold_out";
            return (
              <li
                key={row.slug}
                className="flex items-center justify-between gap-3 border-t border-line py-2 first:border-t-0 first:pt-0"
              >
                <Link
                  href={`/p/${row.slug}`}
                  className="min-w-0 truncate text-footnote text-ink underline-offset-2 hover:underline"
                >
                  {row.name}
                </Link>
                <span
                  className={cn(
                    "inline-flex shrink-0 items-center gap-1.5 rounded-pill px-2 py-0.5 text-caption font-medium whitespace-nowrap",
                    soldOut ? "bg-danger/8 text-danger" : "bg-low/12 text-ink-2",
                  )}
                >
                  {soldOut ? null : <span aria-hidden="true" className="size-1.5 rounded-full bg-low" />}
                  {label(row)}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}
