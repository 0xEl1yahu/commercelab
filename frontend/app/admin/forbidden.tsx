import Link from "next/link";

import { SignOutButton } from "@/components/account/auth-form";

export default function AdminForbidden() {
  return (
    <div className="flex flex-1 items-center justify-center bg-surface px-4 py-16">
      <div className="w-full max-w-md rounded-panel border border-line bg-white p-8">
        <p className="text-footnote font-medium text-muted">403 · Access denied</p>
        <h1 className="mt-1 text-title-2 font-semibold tracking-tight text-ink">
          Staff access only
        </h1>
        <p className="mt-3 text-callout text-ink-2">
          Your current account does not have permission to view the admin dashboard.
        </p>
        <div className="mt-6 flex flex-wrap items-center gap-3">
          <Link
            href="/"
            className="inline-flex h-10 items-center rounded-pill bg-ink px-4 text-callout font-medium text-white transition-opacity hover:opacity-90"
          >
            Back to shop
          </Link>
          <SignOutButton redirectTo="/sign-in?next=%2Fadmin" label="Sign out" />
        </div>
      </div>
    </div>
  );
}
