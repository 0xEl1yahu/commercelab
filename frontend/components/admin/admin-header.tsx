"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { formatAge } from "@/lib/admin-format";
import { authClient } from "@/lib/auth-client";
import { cn } from "@/lib/utils";

import type { LiveStatus } from "./use-live-dashboard";
import { useNow } from "./use-now";

type Props = { status?: LiveStatus; updatedAt?: Date; username: string };

const ADMIN_NAV = [
  { href: "/admin", label: "Dashboard" },
  { href: "/admin/insights", label: "Insights" },
] as const;

/** The admin bar: name, section navigation, optional live state, order lookup, and Sign out. */
export function AdminHeader({ status, updatedAt, username }: Props) {
  const router = useRouter();
  const pathname = usePathname();

  async function signOut() {
    try {
      await authClient.signOut();
    } finally {
      router.replace("/sign-in?next=%2Fadmin");
    }
  }

  return (
    <header className="sticky top-0 z-40 border-b border-line bg-white/85 backdrop-blur-xl backdrop-saturate-150">
      <div className="shop-container flex min-h-13 flex-wrap items-center gap-3 py-2 md:gap-4">
        <Link href="/admin" className="shrink-0 text-callout font-semibold tracking-tight text-ink">
          CommerceLab<span className="ml-1.5 font-medium text-muted">Admin</span>
        </Link>
        <nav aria-label="Admin sections" className="flex items-center gap-1">
          {ADMIN_NAV.map((item) => {
            const active = item.href === "/admin" ? pathname === "/admin" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "rounded-pill px-3 py-1 text-footnote font-medium transition-colors",
                  active ? "bg-ink text-white" : "text-ink-2 hover:bg-surface hover:text-ink",
                )}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto flex flex-wrap items-center gap-3 md:gap-4">
          {status && updatedAt ? <LiveLabel status={status} updatedAt={updatedAt} /> : null}
          <form className="order-last flex w-full gap-2 sm:order-none sm:w-auto" onSubmit={(event) => {
            event.preventDefault();
            const value = new FormData(event.currentTarget).get("reference");
            if (typeof value !== "string") return;
            const reference = value.trim().toUpperCase();
            if (/^CL-\d{5,19}$/.test(reference)) router.push(`/admin/orders/${reference}`);
          }}>
            <label htmlFor="find-order" className="sr-only">Order reference</label>
            <input id="find-order" name="reference" placeholder="CL-02417" required pattern="[Cc][Ll]\-\d{5,19}"
              className="min-w-0 flex-1 rounded-lg border border-line px-2.5 py-1 text-callout sm:w-27" />
            <Button type="submit" variant="outline" size="sm">Find order</Button>
          </form>
          <div className="flex items-center gap-2" title={`Signed in as ${username}`}>
            <span
              aria-hidden="true"
              className="grid size-7 place-items-center rounded-full bg-surface text-caption font-semibold text-ink-2 uppercase"
            >
              {username.slice(0, 2)}
            </span>
            <span className="text-footnote text-ink-2 max-md:sr-only">
              <span className="sr-only">Signed in as </span>
              {username}
            </span>
          </div>
          <Button type="button" variant="ghost" size="sm" onClick={signOut} className="-mr-2 text-ink-2">
            Sign out
          </Button>
        </div>
      </div>
    </header>
  );
}

function LiveLabel({ status, updatedAt, className }: { status: LiveStatus; updatedAt: Date; className?: string }) {
  const now = useNow();
  const live = status === "live";
  const age = now ? formatAge(Math.max(0, now.getTime() - updatedAt.getTime())) : null;

  return (
    <div className={cn("flex items-center gap-2 text-caption text-muted", className)}>
      <span aria-hidden="true" className="relative flex size-2">
        {live ? (
          <span
            key={updatedAt.getTime()}
            className="absolute inset-0 animate-ping rounded-full bg-ok/60"
            style={{ animationIterationCount: 1 }}
          />
        ) : null}
        <span
          className={cn(
            "relative size-2 rounded-full transition-colors",
            live ? "bg-ok ring-3 ring-ok/20" : "bg-low ring-3 ring-low/20",
          )}
        />
      </span>
      <span className="tabular-nums whitespace-nowrap">
        {live ? (
          <>
            Live
            {age ? <span className="max-sm:hidden"> · updated {age}</span> : null}
          </>
        ) : (
          "Reconnecting…"
        )}
      </span>
      <span role="status" className="sr-only">
        {live ? "" : "Live updates paused. Reconnecting."}
      </span>
    </div>
  );
}
