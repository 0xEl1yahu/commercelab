import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { AuthForm } from "@/components/account/auth-form";
import { getSession } from "@/lib/admin-api";
import { safeNextPath } from "@/lib/utils";

export const metadata: Metadata = { title: "Create account", robots: { index: false } };
export const dynamic = "force-dynamic";

export default async function CustomerSignUpPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string | string[] }>;
}) {
  const { next } = await searchParams;
  const nextPath = safeNextPath(next);
  const session = await getSession();
  if (session) redirect(nextPath);

  const signInHref = nextPath !== "/account" ? `/sign-in?next=${encodeURIComponent(nextPath)}` : "/sign-in";

  return (
    <div className="flex flex-1 items-center justify-center bg-surface px-4 py-16">
      <div className="w-full max-w-sm rounded-panel border border-line bg-white p-8">
        <h1 className="mb-2 text-2xl font-semibold tracking-tight text-ink">Create account</h1>
        <p className="mb-6 text-callout text-ink-2">
          Orders placed while signed in appear in your account.
        </p>
        <AuthForm mode="sign-up" nextPath={nextPath} />
        <p className="mt-6 text-center text-footnote text-ink-2">
          Already have an account?{" "}
          <Link href={signInHref} className="font-medium text-ink underline-offset-4 hover:underline">
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
