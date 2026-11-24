// Server-side access to the admin API. The browser never holds the JWT: this module
// gets a short-lived token for the current Better Auth session and sends it to FastAPI.

import "server-only";

import { APIError } from "better-auth/api";
import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { apiFetchRaw, ApiError } from "./api";
import { getAuth } from "./auth";

type Query = Record<string, string | string[] | undefined>;

const SIGN_IN = "/admin/sign-in";

/** The signed-in session, or a redirect to the sign-in page. */
export async function requireSession() {
  const session = await getAuth().api.getSession({ headers: await headers() });
  if (!session) redirect(SIGN_IN);
  return session;
}

export type Session = Awaited<ReturnType<typeof requireSession>>;

/**
 * A fresh JWT for the current session (15 minutes). Redirects to sign-in only when
 * there is no session; any other failure is thrown, so a signed-in user is never
 * bounced between /admin and /admin/sign-in.
 */
export async function adminToken(): Promise<string> {
  const requestHeaders = await headers();
  let token: string | undefined;
  try {
    ({ token } = await getAuth().api.getToken({ headers: requestHeaders }));
  } catch (error) {
    if (error instanceof APIError && Number(error.statusCode) === 401) redirect(SIGN_IN);
    throw error;
  }
  if (!token) redirect(SIGN_IN);
  return token;
}

function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined) continue;
    for (const item of Array.isArray(value) ? value : [value]) params.append(key, item);
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

/** GET a JSON admin resource with the bearer token. No session redirects to sign-in; a backend 401 throws ApiError(401). */
export async function adminGet<T>(path: string, query?: Query): Promise<T> {
  const res = await apiFetchRaw(withQuery(path, query), {
    headers: { accept: "application/json", authorization: `Bearer ${await adminToken()}` },
  });
  // A 401 here means the session is fine but the backend refused the token (JWKS URL,
  // iss/aud, clock). Redirecting to sign-in would loop, so it is an error like any other.
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`.trim();
    try {
      const body = (await res.json()) as { detail?: unknown };
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      // Not JSON: keep the status line.
    }
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as T;
}

/** Opens a long-lived stream (SSE) on the backend with the bearer token; the caller relays it. */
export async function adminStream(path: string, signal: AbortSignal): Promise<Response> {
  return apiFetchRaw(path, {
    signal,
    headers: { accept: "text/event-stream", authorization: `Bearer ${await adminToken()}` },
  });
}
