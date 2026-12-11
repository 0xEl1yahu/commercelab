import type { Metadata } from "next";
import Link from "next/link";

import { OrderActions } from "@/components/admin/order-actions";
import { adminGet, requireSession } from "@/lib/admin-api";
import { notFoundOn404 } from "@/lib/api";
import { adminNames } from "@/lib/auth";
import { formatGBP } from "@/lib/money";
import type { AdminOrder } from "@/lib/types";

export const metadata: Metadata = { title: "Order details", robots: { index: false } };

export default async function AdminOrderPage({ params }: { params: Promise<{ reference: string }> }) {
  await requireSession();
  const { reference } = await params;
  const order = await notFoundOn404(adminGet<AdminOrder>(`/admin/orders/${encodeURIComponent(reference)}`));
  const names = await adminNames(
    [order.fulfilled_by, ...order.requests.map((r) => r.decided_by),
      ...order.refunds.flatMap((r) => [r.created_by, r.approved_by])]
      .filter((id): id is string => !!id),
  );
  const status = { pending: "Awaiting payment", paid: "Paid", fulfilled: "Sent", cancelled: "Cancelled" };
  const date = new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium", timeStyle: "short", timeZone: "Europe/London",
  });

  return (
    <section className="shop-container w-full py-8 md:py-12">
      <Link href="/admin" className="text-callout text-muted underline-offset-4 hover:underline">Dashboard</Link>
      <header className="my-6">
        <p className="text-callout text-muted">{status[order.status]} · {date.format(new Date(order.created_at))}</p>
        <h1 className="headline mt-1 text-title-1">{order.reference}</h1>
        <p className="mt-2 text-callout">{order.customer_name} · Customer #{order.customer_number}</p>
        {order.fulfilled_at && (
          <p className="mt-1 text-footnote text-muted">
            Sent {date.format(new Date(order.fulfilled_at))}
            {order.fulfilled_by && ` · ${names[order.fulfilled_by] ?? "Staff"}`}
          </p>
        )}
        {order.cancelled_at && (
          <p className="mt-1 text-footnote text-muted">Cancelled {date.format(new Date(order.cancelled_at))}</p>
        )}
      </header>

      <div className="grid items-start gap-4 lg:grid-cols-[1fr_1fr]">
        <section className="rounded-panel border border-line p-5">
          <h2 className="text-body font-semibold">Items and payment</h2>
          <ul className="my-3 divide-y divide-line text-callout">
            {order.items.map((item) => (
              <li key={item.product_id} className="flex justify-between gap-3 py-2.5">
                <span>{item.product_name} × {item.quantity}</span>
                <span className="shrink-0 tabular-nums">{formatGBP(item.line_total)}</span>
              </li>
            ))}
          </ul>
          <dl className="space-y-2 border-t border-line pt-3 text-callout">
            <div className="flex justify-between"><dt>Charged</dt>
              <dd>{order.charged_amount ? formatGBP(order.charged_amount) : "—"}</dd>
            </div>
            <div className="flex justify-between"><dt>Refunded</dt><dd>{formatGBP(order.refunded_total)}</dd></div>
            <div className="flex justify-between font-semibold">
              <dt>Left to refund</dt><dd>{formatGBP(order.refundable_amount)}</dd>
            </div>
          </dl>
        </section>
        <OrderActions order={order} names={names} />
      </div>
    </section>
  );
}
