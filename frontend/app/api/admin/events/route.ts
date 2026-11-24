import { adminFetchRaw, sessionToken } from "@/lib/admin-api";

// GET /api/admin/events -> GET /admin/events (server-sent events) with the session's JWT.
//
// EventSource can't follow a redirect to a sign-in page or read an error body, so a
// missing session and a refused token are both a plain 401: the browser stops, and
// the page's refetch of /api/admin/dashboard confirms the 401 and goes to sign-in.
// FastAPI ends the stream when the token expires; EventSource then reconnects here
// and gets a fresh token. Closing the page aborts the upstream request.
export const dynamic = "force-dynamic";

function signInRequired(): Response {
  return new Response("Sign in required\n", {
    status: 401,
    headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" },
  });
}

export async function GET(request: Request): Promise<Response> {
  const token = await sessionToken(request.headers);
  if (!token) return signInRequired();

  let upstream: Response;
  try {
    upstream = await adminFetchRaw("/admin/events", token, {
      signal: request.signal,
      headers: { accept: "text/event-stream" },
    });
  } catch {
    return new Response("upstream unavailable\n", {
      status: 502,
      headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" },
    });
  }

  if (upstream.status === 401) {
    await upstream.body?.cancel();
    return signInRequired();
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
