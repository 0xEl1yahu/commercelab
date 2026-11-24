import type { Metadata } from "next";
import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { SignInForm } from "@/components/admin/sign-in-form";
import { getAuth } from "@/lib/auth";

export const metadata: Metadata = { title: "Staff sign-in" };
export const dynamic = "force-dynamic";

export default async function SignInPage() {
  const session = await getAuth().api.getSession({ headers: await headers() });
  if (session) redirect("/admin");

  return (
    <div className="flex flex-1 items-center justify-center bg-surface px-4 py-16">
      <div className="w-full max-w-sm rounded-panel border border-line bg-white p-8">
        <h1 className="mb-6 text-2xl font-semibold tracking-tight text-ink">Staff sign-in</h1>
        <SignInForm />
      </div>
    </div>
  );
}
