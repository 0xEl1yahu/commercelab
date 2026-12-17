import { adminFetchRaw, requireAdminTokenForRequest, type AdminTokenResult } from "@/lib/admin-api";

// GET /api/admin/events -> GET /admin/events (server-sent events) with the admin's JWT.
//
// EventSource can't follow a redirect to a sign-in page or read an error body, so a
// missing session is a plain 401 and a non-admin session is a plain 403.
export const dynamic = "force-dynamic";

function plainStatus(status: number, text: string): Response {
  return new Response(`${text}\n`, {
    status,
    headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" },
  });
}

export async function GET(request: Request): Promise<Response> {
  let authResult: AdminTokenResult;
  try {
    authResult = await requireAdminTokenForRequest(request.headers);
  } catch {
    return plainStatus(502, "upstream unavailable");
  }
  if (!authResult.ok) {
    return authResult.status === 403
      ? plainStatus(403, "Admin access required")
      : plainStatus(401, "Sign in required");
  }

  let upstream: Response;
  try {
    upstream = await adminFetchRaw("/admin/events", authResult.token, {
      signal: request.signal,
      headers: { accept: "text/event-stream" },
    });
  } catch {
    return plainStatus(502, "upstream unavailable");
  }

  if (upstream.status === 401) {
    await upstream.body?.cancel();
    return plainStatus(401, "Sign in required");
  }
  if (upstream.status === 403) {
    await upstream.body?.cancel();
    return plainStatus(403, "Admin access required");
  }
  if (!upstream.ok || !upstream.body) {
    await upstream.body?.cancel();
    return new Response(null, { status: upstream.ok ? 502 : upstream.status });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      "content-type": "text/event-stream",
      // no-transform: keeps Next's compression from buffering the stream.
      "cache-control": "no-cache, no-transform",
      "x-accel-buffering": "no",
    },
  });
}
