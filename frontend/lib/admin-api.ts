// Server-side access to the admin API. The browser never holds the JWT: this module
// gets a short-lived token for the current Better Auth session and sends it to FastAPI.

import "server-only";

import { APIError } from "better-auth/api";
import { headers } from "next/headers";
import { redirect } from "next/navigation";

import { apiFetchRaw, ApiError } from "./api";
import { getAuth } from "./auth";
import { trustedOrigins } from "./auth-config";
import { forwardJson, readJsonBody, upstreamUnavailable } from "./proxy";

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
 * The current session's JWT (15 minutes), or null when there is no session. Never
 * redirects, so route handlers can answer a plain 401; any other failure is thrown.
 */
export async function sessionToken(requestHeaders: Headers): Promise<string | null> {
  try {
    const { token } = await getAuth().api.getToken({ headers: requestHeaders });
    return token || null;
  } catch (error) {
    if (error instanceof APIError && Number(error.statusCode) === 401) return null;
    throw error;
  }
}

/**
 * A fresh JWT for the current session (15 minutes). Redirects to sign-in only when
 * there is no session; any other failure is thrown, so a signed-in user is never
 * bounced between /admin and /admin/sign-in.
 */
export async function adminToken(): Promise<string> {
  const token = await sessionToken(await headers());
  if (!token) redirect(SIGN_IN);
  return token;
}

/** A plain backend request with the bearer token, for the relays in app/api/admin/*. */
export function adminFetchRaw(path: string, token: string, init: RequestInit = {}): Promise<Response> {
  const requestHeaders = new Headers(init.headers);
  requestHeaders.set("authorization", `Bearer ${token}`);
  return apiFetchRaw(path, { ...init, headers: requestHeaders });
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

/** Staff writes from a browser use the existing auth origin and server-side JWT. */
export async function relayAdminMutation(request: Request, path: string): Promise<Response> {
  const origin = request.headers.get("origin");
  const baseUrl = process.env.BETTER_AUTH_URL;
  const responseHeaders = { "cache-control": "no-store" };
  let token: string | null;
  try {
    token = await sessionToken(request.headers);
  } catch {
    return upstreamUnavailable();
  }
  if (!token) return Response.json({ detail: "Sign in required" }, { status: 401, headers: responseHeaders });
  const canonical = baseUrl ? new URL(baseUrl) : null;
  const host = request.headers.get("host");
  const target = canonical && host ? `${canonical.protocol}//${host}` : new URL(request.url).origin;
  if (!canonical || origin !== target || !trustedOrigins(canonical.origin).includes(target)) {
    return Response.json({ detail: "Request origin is not allowed" }, { status: 403, headers: responseHeaders });
  }
  const body = await readJsonBody(request);
  if (body instanceof Response) return body;
  return forwardJson(path, body, { Authorization: `Bearer ${token}` });
}
