import { adminFetchRaw, requireAdminTokenForRequest, type AdminTokenResult } from "@/lib/admin-api";
import { upstreamUnavailable } from "@/lib/proxy";

// GET /api/admin/dashboard?category=&range= -> GET /admin/dashboard with the admin's
// JWT. The page's live refresh calls this; the browser never sees the token.
//   no session          -> 401 {"detail": "Sign in required"} (JSON, never a redirect)
//   non-admin session   -> 403 {"detail": "Admin access required"}
//   backend answered    -> its status and body unchanged (401, 403, 422 and 200 alike)
//   backend unreachable -> 502 {"detail": "upstream unavailable"}
export const dynamic = "force-dynamic";

const FORWARDED = ["category", "range"] as const;

export async function GET(request: Request): Promise<Response> {
  let authResult: AdminTokenResult;
  try {
    authResult = await requireAdminTokenForRequest(request.headers);
  } catch {
    return upstreamUnavailable();
  }
  if (!authResult.ok) {
    const detail = authResult.status === 403 ? "Admin access required" : "Sign in required";
    return Response.json(
      { detail },
      { status: authResult.status, headers: { "cache-control": "no-store" } },
    );
  }

  const incoming = new URL(request.url).searchParams;
  const query = new URLSearchParams();
  for (const name of FORWARDED) {
    const value = incoming.get(name);
    if (value !== null) query.set(name, value);
  }
  const search = query.toString();

  let upstream: Response;
  try {
    upstream = await adminFetchRaw(`/admin/dashboard${search ? `?${search}` : ""}`, authResult.token, {
      headers: { accept: "application/json" },
    });
  } catch {
    return upstreamUnavailable();
  }
  const headers = new Headers({ "cache-control": "no-store" });
  const contentType = upstream.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  try {
    return new Response(await upstream.arrayBuffer(), { status: upstream.status, headers });
  } catch {
    return upstreamUnavailable();
  }
}
