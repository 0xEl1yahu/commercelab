"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { formatGBP } from "@/lib/money";
import type { AftercareQueue } from "@/lib/types";

import { Panel } from "./panel";
import { useNow } from "./use-now";

const TIME = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit", minute: "2-digit", timeZone: "Europe/London",
});

function QueueRow({ reference, label, detail, amount }: {
  reference: string; label: ReactNode; detail: string; amount: string | null;
}) {
  return (
    <li className="border-t border-line">
      <Link href={`/admin/orders/${reference}`}
        className="flex items-center justify-between gap-4 rounded-lg py-2.5 text-callout hover:text-accent">
        <span className="min-w-0">
          <span className="block font-medium">{label} · {reference}</span>
          <span className="block text-footnote text-muted">{detail}</span>
        </span>
        {amount && <span className="shrink-0 tabular-nums">{formatGBP(amount)}</span>}
      </Link>
    </li>
  );
}

export function RequestsPanel({ queue }: { queue: AftercareQueue }) {
  const now = useNow();
  const open = queue.open_requests;
  const unresolved = queue.unresolved_refunds;
  const automatic = queue.recent_automatic_refunds;
  return (
    <Panel title="Requests">
      <ul>
        {open.map((row) => (
          <QueueRow key={`request-${row.id}`} reference={row.reference} amount={row.amount}
            label={row.kind === "cancel" ? "Cancellation" : "Refund request"}
            detail={`${row.customer_name} · #${row.customer_number} · ${now && now.getTime() >= Date.parse(row.undo_until)
              ? "Ready to decide" : `Cooling off until ${TIME.format(new Date(row.undo_until))}`}`} />
        ))}
        {unresolved.map((row) => (
          <QueueRow key={`refund-${row.id}`} reference={row.reference} amount={row.amount}
            label={row.status === "failed" ? "Refund needs attention" : "Refund processing"}
            detail={`${row.customer_name} · #${row.customer_number}`} />
        ))}
        {automatic.map((row) => (
          <QueueRow key={`refund-${row.id}`} reference={row.reference} amount={row.amount}
            label="Automatically refunded"
            detail={`${row.customer_name} · #${row.customer_number} · Charged after cancellation`} />
        ))}
      </ul>
      {open.length + unresolved.length + automatic.length === 0 && (
        <p className="py-2 text-callout text-muted">No requests or refunds to review.</p>
      )}
    </Panel>
  );
}
