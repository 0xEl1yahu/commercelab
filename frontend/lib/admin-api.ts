// Server-side access to authenticated FastAPI routes (/admin/* and /me/*).
// The browser never holds a JWT: this module verifies the Better Auth session
// and role first, then mints a short-lived token server-side for FastAPI.

import "server-only";

import { APIError } from "better-auth/api";
import { headers } from "next/headers";
import { forbidden, redirect } from "next/navigation";

import { apiFetchRaw, ApiError } from "./api";
import { getAuth } from "./auth";
import { trustedOrigins } from "./auth-config";
import { forwardJson, readJsonBody, upstreamUnavailable } from "./proxy";

type Query = Record<string, string | string[] | undefined>;

const CUSTOMER_SIGN_IN = "/sign-in";

export type UserRole = "customer" | "admin";

export async function getSession(requestHeaders?: Headers) {
  const hdrs = requestHeaders ?? (await headers());
  return getAuth().api.getSession({ headers: hdrs });
}

export type Session = NonNullable<Awaited<ReturnType<typeof getSession>>>;

export function sessionRole(session: Session | null | undefined): UserRole {
  const role = (session?.user as { role?: unknown } | undefined)?.role;
  return role === "admin" ? "admin" : "customer";
}

export function isAdminSession(session: Session | null | undefined): boolean {
  return session != null && sessionRole(session) === "admin";
}

function adminSignInUrl(nextPath = "/admin"): string {
  return `${CUSTOMER_SIGN_IN}?next=${encodeURIComponent(nextPath)}`;
}

/** Requires a signed-in admin session. Redirects when unauthenticated; returns HTTP 403 for customers. */
export async function requireAdminSession(nextPath = "/admin"): Promise<Session> {
  const session = await getSession();
  if (!session) redirect(adminSignInUrl(nextPath));
  if (!isAdminSession(session)) forbidden();
  return session;
}

/** Backwards-compatible alias for admin pages. */
export const requireSession = requireAdminSession;

/** Requires any signed-in session (customer or admin). Redirects to /sign-in when unauthenticated. */
export async function requireAuthenticatedSession(nextPath?: string): Promise<Session> {
  const session = await getSession();
  if (!session) {
    const target = nextPath
      ? `${CUSTOMER_SIGN_IN}?next=${encodeURIComponent(nextPath)}`
      : CUSTOMER_SIGN_IN;
    redirect(target);
  }
  return session;
}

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

export type AdminTokenResult =
  | { ok: true; token: string }
  | { ok: false; status: 401 | 403 };

/**
 * Verifies the request has an admin session BEFORE minting a JWT, so a customer
 * session never produces an admin-bound token.
 */
export async function requireAdminTokenForRequest(
  requestHeaders: Headers,
): Promise<AdminTokenResult> {
  const session = await getSession(requestHeaders);
  if (!session) return { ok: false, status: 401 };
  if (!isAdminSession(session)) return { ok: false, status: 403 };
  const token = await sessionToken(requestHeaders);
  if (!token) return { ok: false, status: 401 };
  return { ok: true, token };
}

/**
 * A fresh JWT for the current admin session (15 minutes). Redirects to sign-in when
 * unauthenticated, returns HTTP 403 for non-admins, and rethrows unexpected failures.
 */
export async function adminToken(nextPath = "/admin"): Promise<string> {
  await requireAdminSession(nextPath);
  const token = await sessionToken(await headers());
  if (!token) redirect(adminSignInUrl(nextPath));
  return token;
}

/** A fresh JWT for any signed-in session (customer or admin). */
export async function authenticatedToken(nextPath?: string): Promise<string> {
  await requireAuthenticatedSession(nextPath);
  const token = await sessionToken(await headers());
  if (!token) {
    const target = nextPath
      ? `${CUSTOMER_SIGN_IN}?next=${encodeURIComponent(nextPath)}`
      : CUSTOMER_SIGN_IN;
    redirect(target);
  }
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

async function bearerGet<T>(token: string, path: string, query?: Query): Promise<T> {
  const res = await apiFetchRaw(withQuery(path, query), {
    headers: { accept: "application/json", authorization: `Bearer ${token}` },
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

/** GET a JSON admin resource with the admin bearer token. */
export async function adminGet<T>(path: string, query?: Query, nextPath = "/admin"): Promise<T> {
  return bearerGet<T>(await adminToken(nextPath), path, query);
}

/** GET a JSON authenticated resource (/me/*) with the signed-in user's bearer token. */
export async function authenticatedGet<T>(
  path: string,
  query?: Query,
  nextPath?: string,
): Promise<T> {
  return bearerGet<T>(await authenticatedToken(nextPath), path, query);
}

/** Opens a long-lived stream (SSE) on the backend with the bearer token; the caller relays it. */
export async function adminStream(path: string, signal: AbortSignal): Promise<Response> {
  return apiFetchRaw(path, {
    signal,
    headers: { accept: "text/event-stream", authorization: `Bearer ${await adminToken()}` },
  });
}

export function isTrustedMutationOrigin(request: Request): boolean {
  const origin = request.headers.get("origin");
  const baseUrl = process.env.BETTER_AUTH_URL;
  const canonical = baseUrl ? new URL(baseUrl) : null;
  const host = request.headers.get("host");
  const target = canonical && host ? `${canonical.protocol}//${host}` : new URL(request.url).origin;
  return Boolean(canonical && origin === target && trustedOrigins(canonical.origin).includes(target));
}

/** Staff writes from a browser use the existing auth origin and server-side admin JWT. */
export async function relayAdminMutation(request: Request, path: string): Promise<Response> {
  const responseHeaders = { "cache-control": "no-store" };
  let authResult: AdminTokenResult;
  try {
    authResult = await requireAdminTokenForRequest(request.headers);
  } catch {
    return upstreamUnavailable();
  }
  if (!authResult.ok) {
    const detail = authResult.status === 403 ? "Admin access required" : "Sign in required";
    return Response.json({ detail }, { status: authResult.status, headers: responseHeaders });
  }
  if (!isTrustedMutationOrigin(request)) {
    return Response.json({ detail: "Request origin is not allowed" }, { status: 403, headers: responseHeaders });
  }
  const body = await readJsonBody(request);
  if (body instanceof Response) return body;
  return forwardJson(path, body, { Authorization: `Bearer ${authResult.token}` });
}
