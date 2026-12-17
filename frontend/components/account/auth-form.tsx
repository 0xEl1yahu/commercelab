"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { authClient } from "@/lib/auth-client";
import { attemptStorage, clearAttempt } from "@/lib/checkout-attempt";

const SIGN_IN_MISMATCH = "That email and password don't match.";
const SIGN_UP_FALLBACK = "We couldn't create your account. Check your details and try again.";

type AuthFormProps = {
  mode: "sign-in" | "sign-up";
  nextPath: string;
};

export function AuthForm({ mode, nextPath }: AuthFormProps) {
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const email = String(data.get("email") ?? "").trim();
    const password = String(data.get("password") ?? "");
    const name = String(data.get("name") ?? "").trim();

    setPending(true);
    setError(null);
    try {
      if (mode === "sign-up") {
        if (!name) {
          setError("Enter your name.");
          return;
        }
        if (password.length < 8) {
          setError("Password must be at least 8 characters.");
          return;
        }
        const { error: failure } = await authClient.signUp.email({
          name,
          email,
          password,
        });
        if (failure) {
          setError(failure.message || SIGN_UP_FALLBACK);
          return;
        }
      } else {
        const { error: failure } = await authClient.signIn.email({
          email,
          password,
        });
        if (failure) {
          setError(SIGN_IN_MISMATCH);
          return;
        }
      }
      // Full navigation clears any pre-auth Next.js Router Cache entries (e.g. a
      // prefetched /admin -> /sign-in redirect) and loads the destination fresh.
      window.location.assign(nextPath);
    } catch {
      setError(mode === "sign-up" ? SIGN_UP_FALLBACK : SIGN_IN_MISMATCH);
    } finally {
      setPending(false);
    }
  }

  return (
    <form method="post" onSubmit={onSubmit} className="flex flex-col gap-5" noValidate>
      {mode === "sign-up" && (
        <div className="flex flex-col gap-1.5">
          <label htmlFor="name" className="text-footnote font-medium text-ink">
            Full name
          </label>
          <Input
            id="name"
            name="name"
            type="text"
            autoComplete="name"
            required
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "auth-error" : undefined}
            className="h-11 rounded-tile bg-white px-3 text-body"
          />
        </div>
      )}
      <div className="flex flex-col gap-1.5">
        <label htmlFor="email" className="text-footnote font-medium text-ink">
          Email
        </label>
        <Input
          id="email"
          name="email"
          type="email"
          autoComplete="email"
          autoCapitalize="none"
          spellCheck={false}
          required
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "auth-error" : undefined}
          className="h-11 rounded-tile bg-white px-3 text-body"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="password" className="text-footnote font-medium text-ink">
          Password
        </label>
        <Input
          id="password"
          name="password"
          type="password"
          autoComplete={mode === "sign-up" ? "new-password" : "current-password"}
          minLength={mode === "sign-up" ? 8 : undefined}
          required
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "auth-error" : undefined}
          className="h-11 rounded-tile bg-white px-3 text-body"
        />
        {mode === "sign-up" && (
          <p className="text-caption text-muted">At least 8 characters.</p>
        )}
      </div>
      <p id="auth-error" role="alert" className="text-footnote text-danger empty:hidden">
        {error}
      </p>
      <Button type="submit" size="lg" disabled={pending}>
        {mode === "sign-up" ? "Create account" : "Sign in"}
      </Button>
    </form>
  );
}

export function SignOutButton({
  redirectTo = "/",
  label = "Sign out",
  variant = "outline",
}: {
  redirectTo?: string;
  label?: string;
  variant?: "outline" | "default";
}) {
  const router = useRouter();
  const [pending, setPending] = useState(false);

  async function onSignOut() {
    setPending(true);
    try {
      clearAttempt(attemptStorage());
      await authClient.signOut();
      router.replace(redirectTo);
      router.refresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <Button type="button" variant={variant} onClick={onSignOut} disabled={pending}>
      {label}
    </Button>
  );
}

export function HeaderAuthLink() {
  const { data: session } = authClient.useSession();
  const href = session ? "/account" : "/sign-in";
  const label = session ? "Account" : "Sign in";

  return (
    <Link
      href={href}
      className="text-footnote whitespace-nowrap text-ink-2 transition-colors hover:text-ink"
    >
      {label}
    </Link>
  );
}
