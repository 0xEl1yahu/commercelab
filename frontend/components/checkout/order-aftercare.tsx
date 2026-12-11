"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { useNow } from "@/components/admin/use-now";
import { Button } from "@/components/ui/button";
import { formatGBP } from "@/lib/money";
import type { CustomerRefund, Order } from "@/lib/types";

const TIME = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit", minute: "2-digit", timeZone: "Europe/London",
});

export function refundMessage(refund: CustomerRefund) {
  const amount = formatGBP(refund.amount);
  switch (refund.status) {
    case "succeeded": return `${amount} refunded to your card.`;
    case "failed": return `Your ${amount} refund needs attention.`;
    default: return `Your ${amount} refund is processing.`;
  }
}

export function OrderAftercare({ order }: { order: Order }) {
  const router = useRouter();
  const now = useNow();
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submission = useRef<{ body: string; key: string } | null>(null);
  const sending = useRef(false);
  const open = order.requests.find((request) => request.status === "open");
  const remaining = open && now ? Date.parse(open.undo_until) - now.getTime() : null;
  const canUndo = !!open?.can_withdraw && (remaining === null || remaining > 0);
  const path = `/api/orders/${encodeURIComponent(order.token)}/requests`;
  const standaloneRefunds = order.refunds.filter((refund) => !order.requests.some((r) => r.refund?.id === refund.id));

  async function mutate(kind: "cancel" | "refund" | "withdraw", requestId?: number) {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    setError("");
    const body = JSON.stringify(kind === "refund" ? { kind, reason } : { kind });
    if (kind !== "withdraw" && submission.current?.body !== body) {
      submission.current = { body, key: crypto.randomUUID() };
    }
    try {
      const response = await fetch(kind === "withdraw" ? `${path}/${requestId}/withdraw` : path, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(kind !== "withdraw" && submission.current ? { "Idempotency-Key": submission.current.key } : {}),
        },
        body: kind === "withdraw" ? "{}" : body,
      });
      if (!response.ok) {
        const result = await response.json().catch(() => null);
        setError(typeof result?.detail === "string" && response.status < 500
          ? result.detail : "We couldn’t confirm your request. Try again.");
        if (response.status === 409) router.refresh();
        return;
      }
      submission.current = null;
      setConfirmCancel(false);
      setReason("");
      router.refresh();
    } catch {
      setError("We couldn’t confirm your request. Try again.");
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  if (!order.actions.can_request_cancel && !order.actions.can_request_refund
      && order.requests.length === 0 && standaloneRefunds.length === 0) return null;

  return (
    <div className="space-y-4 text-left">
      {open && (
        <section className="space-y-3 rounded-panel border border-line bg-surface px-5 py-4">
          <h2 className="font-semibold">{open.kind === "cancel" ? "Cancellation requested" : "Refund requested"}</h2>
          {canUndo ? (
            <>
              <p className="text-callout text-muted">
                You can undo until {TIME.format(new Date(open.undo_until))}.
                {remaining === null ? "" : ` ${Math.ceil(remaining / 60_000)} min left.`}
              </p>
              {remaining !== null && (
                <progress className="h-1.5 w-full accent-accent" aria-label="Undo time remaining"
                  max={order.undo_minutes * 60_000} value={Math.min(remaining, order.undo_minutes * 60_000)} />
              )}
              <Button type="button" variant="outline" disabled={busy} onClick={() => void mutate("withdraw", open.id)}>Undo</Button>
            </>
          ) : (
            <p className="text-callout text-muted">The undo window has closed. Check this page for our answer.</p>
          )}
        </section>
      )}

      {order.actions.can_request_cancel && (
        <section className="space-y-3 rounded-panel border border-line px-5 py-4">
          <h2 className="font-semibold">Changed your mind?</h2>
          <p className="text-callout text-muted">
            {confirmCancel
              ? `You’ll have ${order.undo_minutes} minutes to undo your request.`
              : "You can ask us to cancel until we send your order."}
          </p>
          {confirmCancel ? (
            <div className="flex flex-wrap gap-2">
              <Button disabled={busy} onClick={() => void mutate("cancel")}>Send cancellation request</Button>
              <Button variant="ghost" disabled={busy} onClick={() => setConfirmCancel(false)}>Keep order</Button>
            </div>
          ) : (
            <Button variant="outline" onClick={() => setConfirmCancel(true)}>Ask to cancel</Button>
          )}
        </section>
      )}

      {order.actions.can_request_refund && (
        <form className="space-y-3 rounded-panel border border-line px-5 py-4" onSubmit={(event) => {
          event.preventDefault();
          void mutate("refund");
        }}>
          <h2 className="font-semibold">Request a refund</h2>
          <label className="block text-callout" htmlFor="refund-reason">What happened?</label>
          <textarea id="refund-reason" value={reason} onChange={(event) => setReason(event.target.value)}
            maxLength={1000} required rows={3} className="w-full rounded-lg border border-line px-3 py-2 text-callout" />
          <p className="text-caption text-muted">{reason.length}/1000 · You’ll have {order.undo_minutes} minutes to undo it.</p>
          <Button type="submit" disabled={busy || !reason.trim()}>Send refund request</Button>
        </form>
      )}

      {error && <p role="alert" className="text-callout text-danger">{error}</p>}

      {order.requests.filter((request) => request.status !== "open").map((request) => (
        <section key={request.id} className="space-y-1 rounded-panel bg-surface px-5 py-4 text-callout">
          <h2 className="font-semibold">
            {request.kind === "cancel" ? "Cancellation" : "Refund"} request {request.status}
          </h2>
          {request.refund && <p>{refundMessage(request.refund)}</p>}
          {request.admin_note && <p className="whitespace-pre-wrap text-muted">{request.admin_note}</p>}
        </section>
      ))}

      {standaloneRefunds.map((refund) => (
        <section key={refund.id} className="rounded-panel bg-surface px-5 py-4 text-callout">
          <p className="font-semibold">{refundMessage(refund)}</p>
          {refund.customer_note && <p className="mt-1 whitespace-pre-wrap text-muted">{refund.customer_note}</p>}
        </section>
      ))}
    </div>
  );
}
