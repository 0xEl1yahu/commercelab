"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { formatRelative } from "@/lib/admin-format";
import { formatGBP } from "@/lib/money";
import type { LatestOrder } from "@/lib/types";
import { cn } from "@/lib/utils";

import { EmptyState, Panel } from "./panel";
import { useNow } from "./use-now";

const STATUS: Record<LatestOrder["status"], { label: string; className: string }> = {
  pending: { label: "Awaiting payment", className: "text-ink-2" },
  paid: { label: "Paid", className: "text-muted" },
  fulfilled: { label: "Fulfilled", className: "text-muted" },
  cancelled: { label: "Cancelled", className: "text-danger" },
};

/** How long a newly arrived order stays highlighted. */
const FRESH_MS = 6_000;

const TIME = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "Europe/London",
});

/** "Desk Mat ×2, USB-C Cable": a quantity of one goes without saying. */
function summary(order: LatestOrder): string {
  return order.lines.map((l) => (l.quantity > 1 ? `${l.name} ×${l.quantity}` : l.name)).join(", ");
}

/**
 * The newest orders of any status. Orders that arrive while the page is open are
 * highlighted for a few seconds. Remounted (keyed) when the filter changes, so a new
 * filter's orders aren't all "new".
 */
export function LiveOrders({ orders }: { orders: LatestOrder[] }) {
  const now = useNow();
  const [seen, setSeen] = useState(() => new Set(orders.map((o) => o.reference)));
  const fresh = orders.some((o) => !seen.has(o.reference));

  useEffect(() => {
    if (!fresh) return;
    const timer = setTimeout(() => setSeen(new Set(orders.map((o) => o.reference))), FRESH_MS);
    return () => clearTimeout(timer);
  }, [fresh, orders]);

  return (
    <Panel title="Live orders">
      {orders.length === 0 ? (
        <EmptyState />
      ) : (
        <ol className="-mx-2 flex flex-col">
          {orders.map((order) => {
            const status = STATUS[order.status];
            const isNew = !seen.has(order.reference);
            return (
              <li
                key={order.reference}
                className={cn(
                  "flex items-start justify-between gap-3 rounded-lg px-2 py-2 transition-colors duration-1000",
                  isNew && "bg-accent/6 duration-150",
                )}
              >
                <div className="min-w-0">
                  <p className="truncate text-footnote text-ink" title={summary(order)}>
                    <Link href={`/admin/orders/${order.reference}`} className="hover:underline">
                      {summary(order)}
                    </Link>
                  </p>
                  <p className="truncate text-caption text-muted">
                    <time dateTime={order.placed_at}>
                      {now ? formatRelative(order.placed_at, now) : TIME.format(new Date(order.placed_at))}
                    </time>
                    {" · "}
                    <span className={status.className}>{status.label}</span>
                    {order.city ? ` · ${order.city}` : null}
                  </p>
                </div>
                <span
                  className={cn(
                    "shrink-0 text-footnote font-medium tabular-nums",
                    order.status === "cancelled" ? "text-danger" : "text-ink",
                  )}
                >
                  {formatGBP(order.amount)}
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </Panel>
  );
}
