"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { authClient } from "@/lib/auth-client";

const MISMATCH = "That username and password don't match.";

export function SignInForm() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setPending(true);
    setError(null);
    try {
      const { error: failure } = await authClient.signIn.username({
        username: String(data.get("username") ?? ""),
        password: String(data.get("password") ?? ""),
      });
      if (failure) {
        setError(MISMATCH);
        return;
      }
      router.replace("/admin");
    } catch {
      setError(MISMATCH);
    } finally {
      setPending(false);
    }
  }

  return (
    <form method="post" onSubmit={onSubmit} className="flex flex-col gap-5" noValidate>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="username" className="text-footnote font-medium text-ink">
          Username
        </label>
        <Input
          id="username"
          name="username"
          type="text"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          required
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "sign-in-error" : undefined}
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
          autoComplete="current-password"
          required
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "sign-in-error" : undefined}
          className="h-11 rounded-tile bg-white px-3 text-body"
        />
      </div>
      <p id="sign-in-error" role="alert" className="text-footnote text-danger empty:hidden">
        {error}
      </p>
      <Button type="submit" size="lg" disabled={pending}>
        Sign in
      </Button>
    </form>
  );
}
