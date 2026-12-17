import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { AuthForm } from "@/components/account/auth-form";
import { getSession } from "@/lib/admin-api";
import { safeNextPath } from "@/lib/utils";

export const metadata: Metadata = { title: "Sign in", robots: { index: false } };
export const dynamic = "force-dynamic";

export default async function CustomerSignInPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string | string[] }>;
}) {
  const { next } = await searchParams;
  const nextPath = safeNextPath(next);
  const session = await getSession();
  if (session) redirect(nextPath);

  const signUpHref = nextPath !== "/account" ? `/sign-up?next=${encodeURIComponent(nextPath)}` : "/sign-up";

  return (
    <div className="flex flex-1 items-center justify-center bg-surface px-4 py-16">
      <div className="w-full max-w-sm rounded-panel border border-line bg-white p-8">
        <h1 className="mb-2 text-2xl font-semibold tracking-tight text-ink">Sign in</h1>
        <p className="mb-6 text-callout text-ink-2">
          View your orders and pre-fill your contact details at checkout.
        </p>
        <AuthForm mode="sign-in" nextPath={nextPath} />
        <p className="mt-6 text-center text-footnote text-ink-2">
          New to CommerceLab?{" "}
          <Link href={signUpHref} className="font-medium text-ink underline-offset-4 hover:underline">
            Create an account
          </Link>
        </p>
      </div>
    </div>
  );
}
