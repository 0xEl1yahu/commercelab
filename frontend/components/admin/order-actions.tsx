"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { formatGBP } from "@/lib/money";
import type { AdminOrder } from "@/lib/types";

const DATE = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Europe/London",
});
const STATUS = { pending: "Processing", unknown: "Awaiting confirmation", failed: "Needs attention", succeeded: "Refunded" };

export function OrderActions({ order, names }: { order: AdminOrder; names: Record<string, string> }) {
  const router = useRouter();
  const open = order.requests.find((request) => request.status === "open");
  const ready = !!open?.can_approve;
  const waitMs = open && !ready ? Date.parse(open.undo_until) - Date.parse(order.as_of) : null;
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [confirmCancel, setConfirmCancel] = useState<{ requestId: number | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [progress, setProgress] = useState<{ asOf: string; elapsedMs: number } | null>(null);
  const inFlight = useRef(false);
  const orderPath = `/api/admin/orders/${encodeURIComponent(order.reference)}`;
  const elapsedMs = progress?.asOf === order.as_of ? progress.elapsedMs : 0;
  const undoWindowMs = open ? Date.parse(open.undo_until) - Date.parse(open.created_at) : 0;
  const approvalAmount = open?.kind === "cancel" ? order.refundable_amount : amount.trim();
  const validApprovalAmount = /^[0-9]{1,10}(\.[0-9]{1,2})?$/.test(approvalAmount) && /[1-9]/.test(approvalAmount);

  useEffect(() => {
    if (waitMs === null) return;
    const started = performance.now();
    const tick = setInterval(() => setProgress({ asOf: order.as_of, elapsedMs: performance.now() - started }), 1_000);
    const timeout = setTimeout(() => router.refresh(), Math.max(250, waitMs + 250));
    return () => {
      clearInterval(tick);
      clearTimeout(timeout);
    };
  }, [waitMs, order.as_of, router]);

  async function run(path: string, body: Record<string, unknown> = {}) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(path, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      if (!response.ok) {
        const result = await response.json().catch(() => null);
        setError(typeof result?.detail === "string" && response.status < 500
          ? result.detail : "The action couldn’t be confirmed. Refresh the order and try again.");
        if (response.status === 409) router.refresh();
        return;
      }
      setConfirmCancel(null);
      setNote("");
      setAmount("");
      router.refresh();
    } catch {
      setError("The action couldn’t be confirmed. Refresh the order and try again.");
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <section className="space-y-3 rounded-panel border border-line p-5">
        <h2 className="text-body font-semibold">Order actions</h2>
        {order.status === "paid" && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="outline" disabled={busy || !order.actions.can_fulfil}
                onClick={() => void run(`${orderPath}/fulfil`)}>Mark as sent</Button>
              <Button variant="outline" disabled={busy || !order.actions.can_cancel}
                onClick={() => setConfirmCancel({ requestId: order.actions.open_cancellation_id })}>Cancel order and refund</Button>
            </div>
            {open?.kind === "cancel" && (
              <p className="text-footnote text-muted">Sending is blocked while the cancellation request is open.</p>
            )}
            {confirmCancel && (
              <div className="space-y-2 rounded-lg bg-surface p-3">
                <p className="text-callout">Cancel this order and refund {formatGBP(order.refundable_amount)}?</p>
                <div className="flex flex-wrap gap-2">
                  <Button disabled={busy || !order.actions.can_cancel} onClick={() => void run(`${orderPath}/cancel`, {
                    note, expected_request_id: confirmCancel.requestId,
                  })}>Confirm cancellation</Button>
                  <Button variant="ghost" disabled={busy} onClick={() => setConfirmCancel(null)}>Keep order</Button>
                </div>
              </div>
            )}
          </>
        )}
        {open && (
          <div className="space-y-3 border-t border-line pt-3">
            <h3 className="text-callout font-semibold">{open.kind === "cancel" ? "Cancellation request" : "Refund request"}</h3>
            {open.reason && <p className="whitespace-pre-wrap text-callout">{open.reason}</p>}
            <p className="text-footnote text-muted">
              {ready ? "Ready to decide" : `You can decide from ${DATE.format(new Date(open.undo_until))}.`}
            </p>
            {waitMs !== null && (
              <progress className="h-1.5 w-full accent-accent" aria-label="Cooling-off time remaining"
                max={Math.max(1, undoWindowMs)} value={Math.max(0, Math.min(undoWindowMs, waitMs - elapsedMs))} />
            )}
            {open.kind === "refund" && (
              <label className="block text-callout">
                Refund amount (£)
                <input value={amount} onChange={(event) => setAmount(event.target.value)}
                  inputMode="decimal" disabled={!ready} className="mt-1 block w-36 rounded-lg border border-line px-3 py-2" />
              </label>
            )}
            <div className="flex flex-wrap gap-2">
              <Button disabled={busy || !ready || !validApprovalAmount}
                onClick={() => void run(`/api/admin/requests/${open.id}/approve`, {
                  note, ...(open.kind === "refund" ? { amount: approvalAmount } : {}),
                })}>{validApprovalAmount ? `Approve and refund ${formatGBP(approvalAmount)}` : "Approve request"}</Button>
              <Button variant="outline" disabled={busy || !open.can_decline}
                onClick={() => void run(`/api/admin/requests/${open.id}/decline`, { note })}>Decline request</Button>
            </div>
          </div>
        )}
        {(open || confirmCancel) && (
          <label className="block text-callout">
            Note to customer (optional)
            <textarea value={note} onChange={(event) => setNote(event.target.value)} maxLength={500} rows={2}
              className="mt-1 block w-full rounded-lg border border-line px-3 py-2" />
          </label>
        )}
        {order.status !== "paid" && !open && (
          <p className="text-callout text-muted">There are no open requests for this order.</p>
        )}
        {error && <p role="alert" className="text-callout text-danger">{error}</p>}
      </section>

      {order.requests.some((r) => r.status !== "open") && (
        <section className="rounded-panel border border-line p-5">
          <h2 className="text-body font-semibold">Request history</h2>
          {order.requests.filter((r) => r.status !== "open").map((request) => (
            <div key={request.id} className="mt-3 border-t border-line pt-3 text-callout">
              <p className="font-medium capitalize">{request.kind} request #{request.id} · {request.status}</p>
              {request.decided_by && <p className="text-muted">{names[request.decided_by] ?? "Staff"}</p>}
              {request.reason && <p className="whitespace-pre-wrap">{request.reason}</p>}
              {request.admin_note && <p className="whitespace-pre-wrap text-muted">{request.admin_note}</p>}
            </div>
          ))}
          {order.has_more_requests && <p className="mt-3 text-footnote text-muted">Showing recent requests.</p>}
        </section>
      )}

      {order.refunds.length > 0 && (
        <section className="rounded-panel border border-line p-5">
          <h2 className="text-body font-semibold">Refunds</h2>
          {order.refunds.map((refund) => {
            const origin = refund.source === "late_charge" ? "Automatic · charged after cancellation"
              : refund.source === "admin_cancel" ? `Cancelled by ${names[refund.created_by ?? ""] ?? "staff"}`
                : refund.source === "request" ? `Customer request #${refund.request_id}${
                  refund.approved_by ? `, approved by ${names[refund.approved_by] ?? "staff"}` : ""
                }` : "Historical";
            return (
              <div key={refund.id} className="mt-3 space-y-1 border-t border-line pt-3 text-callout">
                <p className="font-medium">{formatGBP(refund.amount)} · {STATUS[refund.status]}</p>
                <p className="text-muted">{origin}</p>
                {refund.reason && <p className="whitespace-pre-wrap text-muted">{refund.reason}</p>}
                {refund.can_retry && (
                  <Button size="sm" variant="outline" disabled={busy}
                    onClick={() => void run(`/api/admin/refunds/${refund.id}/retry`, { expected_attempt: refund.attempt_no })}>
                    Retry refund
                  </Button>
                )}
              </div>
            );
          })}
          {order.has_more_refunds && <p className="mt-3 text-footnote text-muted">Showing recent and unresolved refunds.</p>}
        </section>
      )}
    </div>
  );
}
