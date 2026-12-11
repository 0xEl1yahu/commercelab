import type { ReactNode } from "react";

import { formatPercent } from "@/lib/admin-format";
import { formatGBP } from "@/lib/money";
import type { PaymentsCard as PaymentsFigures } from "@/lib/types";

import { Panel } from "./panel";

/** Fulfilment backlog and payment health. Counts are as of now; rates are for the window. */
export function PaymentsCard({ payments }: { payments: PaymentsFigures }) {
  const { awaiting_fulfilment, failure_rate_percent, unknown_count, unknown_amount, refund_percent } = payments;
  return (
    <Panel title="Orders and payments">
      <dl className="flex flex-col">
        <Row term="Paid, awaiting fulfilment">{awaiting_fulfilment.toLocaleString("en-GB")}</Row>
        <Row term="Payment failure rate">{formatPercent(failure_rate_percent)}</Row>
        <Row term="Unknown, to reconcile">
          {unknown_count > 0 ? (
            <span className="inline-flex items-center gap-1.5 rounded-pill bg-low/12 px-2 py-0.5 text-caption font-medium text-ink-2">
              <span aria-hidden="true" className="size-1.5 rounded-full bg-low" />
              {unknown_count} · {formatGBP(unknown_amount)}
            </span>
          ) : (
            "0"
          )}
        </Row>
        <Row term="Refund share of orders placed">{formatPercent(refund_percent)}</Row>
      </dl>
    </Panel>
  );
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 border-t border-line py-2 first:border-t-0 first:pt-0">
      <dt className="text-footnote text-ink-2">{term}</dt>
      <dd className="text-footnote font-semibold text-ink tabular-nums">{children}</dd>
    </div>
  );
}
