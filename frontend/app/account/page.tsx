import type { Metadata } from "next";
import Link from "next/link";

import { SignOutButton } from "@/components/account/auth-form";
import {
  authenticatedGet,
  isAdminSession,
  requireAuthenticatedSession,
} from "@/lib/admin-api";
import { formatGBP } from "@/lib/money";
import type { AccountOrders } from "@/lib/types";

export const metadata: Metadata = { title: "Account", robots: { index: false } };
export const dynamic = "force-dynamic";

const STATUS_LABEL = {
  pending: "Awaiting payment",
  paid: "Paid",
  fulfilled: "Sent",
  cancelled: "Cancelled",
} as const;

export default async function AccountPage() {
  const session = await requireAuthenticatedSession("/account");
  const history = await authenticatedGet<AccountOrders>("/me/orders", { limit: "20" }, "/account");
  const isAdmin = isAdminSession(session);
  const date = new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Europe/London",
  });

  return (
    <section className="shop-container w-full py-10 md:py-14">
      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-line pb-6">
        <div>
          <h1 className="headline text-title-1 text-ink">Account</h1>
          <p className="mt-1 text-callout text-ink-2">
            {session.user.name} · {session.user.email}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {isAdmin && (
            <Link
              href="/admin"
              className="inline-flex h-10 items-center rounded-pill border border-line bg-white px-4 text-callout font-medium text-ink transition-colors hover:bg-surface"
            >
              Admin dashboard
            </Link>
          )}
          <SignOutButton redirectTo="/" />
        </div>
      </header>

      <div className="mt-8">
        <h2 className="text-title-3 font-semibold text-ink">Orders</h2>
        {history.items.length === 0 ? (
          <div className="mt-4 rounded-panel border border-line bg-surface p-8 text-center">
            <p className="text-body text-ink">You haven&apos;t placed any orders yet.</p>
            <p className="mt-1 text-callout text-ink-2">
              Orders placed while signed in will show up here.
            </p>
            <Link
              href="/"
              className="mt-5 inline-flex h-10 items-center rounded-pill bg-ink px-5 text-callout font-medium text-white transition-opacity hover:opacity-90"
            >
              Browse the shop
            </Link>
          </div>
        ) : (
          <ul className="mt-4 divide-y divide-line rounded-panel border border-line bg-white">
            {history.items.map((order) => (
              <li
                key={order.token}
                className="flex flex-wrap items-center justify-between gap-4 px-5 py-4"
              >
                <div>
                  <Link
                    href={`/orders/${order.token}`}
                    className="text-body font-semibold text-ink underline-offset-4 hover:underline"
                  >
                    {order.reference}
                  </Link>
                  <p className="mt-0.5 text-footnote text-ink-2">
                    {STATUS_LABEL[order.status]} · {date.format(new Date(order.created_at))} ·{" "}
                    {order.item_count} {order.item_count === 1 ? "item" : "items"}
                  </p>
                </div>
                <div className="flex items-center gap-4">
                  <span className="text-body font-medium tabular-nums text-ink">
                    {formatGBP(order.total)}
                  </span>
                  <Link
                    href={`/orders/${order.token}`}
                    className="text-footnote font-medium text-ink-2 underline-offset-4 hover:text-ink hover:underline"
                  >
                    View order
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
