import { getSessionCookie } from "better-auth/cookies";

import { isTrustedMutationOrigin, sessionToken } from "@/lib/admin-api";
import { forwardJson, readJsonBody, upstreamUnavailable } from "@/lib/proxy";

// POST /api/checkout -> POST /checkout, with the Idempotency-Key passed through.
// Any client-supplied Authorization header is ignored. When a Better Auth session
// cookie is present, we enforce trusted-origin CSRF protection and attach the
// server-minted JWT; unauthenticated guest checkouts pass through without an
// Origin requirement.
export async function POST(request: Request): Promise<Response> {
  const forwardHeaders: Record<string, string> = {};
  const key = request.headers.get("idempotency-key");
  if (key !== null) forwardHeaders["Idempotency-Key"] = key;

  if (getSessionCookie(request)) {
    if (!isTrustedMutationOrigin(request)) {
      return Response.json(
        { detail: "Request origin is not allowed" },
        { status: 403, headers: { "cache-control": "no-store" } },
      );
    }
    let token: string | null;
    try {
      token = await sessionToken(request.headers);
    } catch {
      return upstreamUnavailable();
    }
    if (token) {
      forwardHeaders.Authorization = `Bearer ${token}`;
    }
  }

  const body = await readJsonBody(request);
  if (body instanceof Response) return body;
  return forwardJson("/checkout", body, Object.keys(forwardHeaders).length ? forwardHeaders : undefined);
}
