"use client";

import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { authClient } from "@/lib/auth-client";

export default function AdminError({ reset }: { error: Error; reset: () => void }) {
  const router = useRouter();

  async function signOut() {
    try {
      await authClient.signOut();
    } finally {
      router.replace("/sign-in?next=%2Fadmin");
    }
  }

  return (
    <div className="flex flex-1 items-center justify-center bg-surface px-4 py-16">
      <div role="alert" className="w-full max-w-md rounded-panel border border-line bg-white p-8">
        <h1 className="text-2xl font-semibold tracking-tight text-ink">Couldn&apos;t load the dashboard</h1>
        <p className="mt-3 text-callout text-ink-2">
          The server refused your sign-in. Sign out and sign in again, or try later.
        </p>
        <div className="mt-6 flex gap-3">
          <Button type="button" onClick={signOut}>
            Sign out
          </Button>
          <Button type="button" variant="secondary" onClick={reset}>
            Try again
          </Button>
        </div>
      </div>
    </div>
  );
}
