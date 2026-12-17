// The admin relays in app/api/admin/* and checkout relay in app/api/checkout.
// Admin relays must answer plain 401/403 (never a redirect), enforce admin role
// BEFORE minting a JWT, and ignore any client-supplied Authorization header.

import { beforeEach, describe, expect, test, vi } from "vitest";

const getToken = vi.fn();
const getSession = vi.fn();

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ headers: async () => new Headers() }));
vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`REDIRECT ${url}`);
  },
  forbidden: () => {
    throw new Error("FORBIDDEN 403");
  },
}));
vi.mock("./auth", () => ({ getAuth: () => ({ api: { getToken, getSession } }) }));

const dashboard = await import("@/app/api/admin/dashboard/route");
const events = await import("@/app/api/admin/events/route");
const checkout = await import("@/app/api/checkout/route");
const { APIError } = await import("better-auth/api");

const fetchMock = vi.fn<typeof fetch>();

const ADMIN_SESSION = { user: { id: "admin-1", role: "admin" } };
const CUSTOMER_SESSION = { user: { id: "cust-1", role: "customer" } };

beforeEach(() => {
  getToken.mockReset();
  getSession.mockReset();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

const signedInAdmin = () => {
  getSession.mockResolvedValue(ADMIN_SESSION);
  getToken.mockResolvedValue({ token: "jwt" });
};
const signedInCustomer = () => {
  getSession.mockResolvedValue(CUSTOMER_SESSION);
  getToken.mockResolvedValue({ token: "cust-jwt" });
};
const signedOut = () => {
  getSession.mockResolvedValue(null);
  getToken.mockRejectedValue(new APIError("UNAUTHORIZED"));
};

describe("GET /api/admin/dashboard", () => {
  test("no session is a 401 JSON answer, ignoring any client-injected Authorization header", async () => {
    signedOut();
    const res = await dashboard.GET(
      new Request("http://shop.test/api/admin/dashboard?range=7d", {
        headers: { Authorization: "Bearer forged-admin-jwt" },
      }),
    );
    expect(res.status).toBe(401);
    expect(await res.json()).toEqual({ detail: "Sign in required" });
    expect(getToken).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("customer session gets 403 before minting any JWT or calling FastAPI", async () => {
    signedInCustomer();
    const res = await dashboard.GET(
      new Request("http://shop.test/api/admin/dashboard?range=7d", {
        headers: { Authorization: "Bearer forged-admin-jwt" },
      }),
    );
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ detail: "Admin access required" });
    expect(getToken).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("forwards category and range with the bearer token, and the answer unchanged", async () => {
    signedInAdmin();
    fetchMock.mockResolvedValue(
      new Response('{"detail":[{"msg":"bad"}]}', {
        status: 422,
        headers: { "content-type": "application/json" },
      }),
    );
    const res = await dashboard.GET(
      new Request("http://shop.test/api/admin/dashboard?category=monitors&range=week&x=1"),
    );
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/admin\/dashboard\?category=monitors&range=week$/);
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer jwt");
    expect(res.status).toBe(422);
    expect(res.headers.get("content-type")).toBe("application/json");
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(await res.text()).toBe('{"detail":[{"msg":"bad"}]}');
  });

  test("a backend 401 is passed through as it is", async () => {
    signedInAdmin();
    fetchMock.mockResolvedValue(Response.json({ detail: "Sign in required" }, { status: 401 }));
    const res = await dashboard.GET(new Request("http://shop.test/api/admin/dashboard"));
    expect(res.status).toBe(401);
  });

  test("an unreachable backend is a 502", async () => {
    signedInAdmin();
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    const res = await dashboard.GET(new Request("http://shop.test/api/admin/dashboard"));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ detail: "upstream unavailable" });
  });

  test("auth DB failure returns 502 instead of throwing", async () => {
    getSession.mockRejectedValue(new Error("pg down"));
    const res = await dashboard.GET(new Request("http://shop.test/api/admin/dashboard"));
    expect(res.status).toBe(502);
  });
});

describe("GET /api/admin/events", () => {
  test("no session is a plain 401, not a redirect", async () => {
    signedOut();
    const res = await events.GET(
      new Request("http://shop.test/api/admin/events", {
        headers: { Authorization: "Bearer forged-admin-jwt" },
      }),
    );
    expect(res.status).toBe(401);
    expect(res.headers.get("location")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("customer session is a plain 403 before minting a JWT", async () => {
    signedInCustomer();
    const res = await events.GET(new Request("http://shop.test/api/admin/events"));
    expect(res.status).toBe(403);
    expect(getToken).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("a backend 401 becomes a plain 401", async () => {
    signedInAdmin();
    fetchMock.mockResolvedValue(Response.json({ detail: "Sign in required" }, { status: 401 }));
    const res = await events.GET(new Request("http://shop.test/api/admin/events"));
    expect(res.status).toBe(401);
    expect(res.headers.get("content-type")).not.toBe("text/event-stream");
  });

  test("relays the stream with SSE headers, aborting upstream when the browser leaves", async () => {
    signedInAdmin();
    fetchMock.mockResolvedValue(
      new Response("event: activity\ndata: 3\n\n", {
        headers: { "content-type": "text/event-stream" },
      }),
    );
    const browser = new AbortController();
    const res = await events.GET(
      new Request("http://shop.test/api/admin/events", { signal: browser.signal }),
    );
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toBe("text/event-stream");
    expect(res.headers.get("cache-control")).toBe("no-cache, no-transform");
    expect(res.headers.get("x-accel-buffering")).toBe("no");
    expect(await res.text()).toBe("event: activity\ndata: 3\n\n");

    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/admin\/events$/);
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer jwt");
    expect(init?.signal?.aborted).toBe(false);
    browser.abort();
    expect(init?.signal?.aborted).toBe(true);
  });

  test("an unreachable backend is a 502", async () => {
    signedInAdmin();
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    const res = await events.GET(new Request("http://shop.test/api/admin/events"));
    expect(res.status).toBe(502);
  });
});

describe("staff mutation relays", () => {
  const relay = () => import("@/app/api/admin/refunds/[id]/retry/route");
  const context = () => ({ params: Promise.resolve({ id: "32" }) });
  const request = (origin: string, extra: Record<string, string> = {}) =>
    new Request("http://shop.test/api/admin/refunds/32/retry", {
      method: "POST",
      headers: { origin, "content-type": "application/json", ...extra },
      body: JSON.stringify({ expected_attempt: 2 }),
    });

  test("a signed-out mutation returns 401 even with injected Authorization header", async () => {
    signedOut();
    expect(
      (await (await relay()).POST(request("http://shop.test", { Authorization: "Bearer forged" }), context()))
        .status,
    ).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("a customer session mutation returns 403 before minting a JWT", async () => {
    vi.stubEnv("BETTER_AUTH_URL", "http://shop.test");
    signedInCustomer();
    const res = await (await relay()).POST(request("http://shop.test"), context());
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ detail: "Admin access required" });
    expect(getToken).not.toHaveBeenCalled();
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllEnvs();
  });

  test("a signed-in cross-origin mutation never reaches FastAPI", async () => {
    vi.stubEnv("BETTER_AUTH_URL", "http://shop.test");
    signedInAdmin();
    expect((await (await relay()).POST(request("https://other.test"), context())).status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllEnvs();
  });

  test("trusted loopback origins still have to match the request target", async () => {
    vi.stubEnv("BETTER_AUTH_URL", "http://127.0.0.1:3000");
    signedInAdmin();
    const crossOrigin = new Request("http://localhost:3000/api/admin/refunds/32/retry", {
      method: "POST",
      headers: { origin: "http://127.0.0.1:3000", host: "localhost:3000" },
      body: '{"expected_attempt":2}',
    });
    expect((await (await relay()).POST(crossOrigin, context())).status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllEnvs();
  });

  test.each([404, 409, 422])("preserves authenticated mutation errors (%i)", async (status) => {
    vi.stubEnv("BETTER_AUTH_URL", "http://shop.test");
    signedInAdmin();
    const detail = { code: "refund_attempt_changed", detail: "Attempt changed" };
    fetchMock.mockResolvedValue(Response.json(detail, { status }));
    const response = await (await relay()).POST(request("http://shop.test"), context());
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/\/admin\/refunds\/32\/retry$/);
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer jwt");
    expect(init?.body).toBe('{"expected_attempt":2}');
    expect(await response.json()).toEqual(detail);
    expect(response.status).toBe(status);
    expect(response.headers.get("cache-control")).toBe("no-store");
    vi.unstubAllEnvs();
  });
});

describe("POST /api/checkout", () => {
  test("guest checkout without cookie or Origin passes through and ignores injected Authorization", async () => {
    fetchMock.mockResolvedValue(Response.json({ token: "t1" }, { status: 201 }));
    const res = await checkout.POST(
      new Request("http://shop.test/api/checkout", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "idempotency-key": "k-1",
          Authorization: "Bearer forged",
        },
        body: JSON.stringify({ items: [] }),
      }),
    );
    expect(res.status).toBe(201);
    const [, init] = fetchMock.mock.calls[0];
    expect(new Headers(init?.headers).get("authorization")).toBeNull();
    expect(new Headers(init?.headers).get("idempotency-key")).toBe("k-1");
  });

  test("signed-in checkout enforces trusted origin and forwards server-minted JWT", async () => {
    vi.stubEnv("BETTER_AUTH_URL", "http://shop.test");
    signedInCustomer();
    fetchMock.mockResolvedValue(Response.json({ token: "t2" }, { status: 201 }));

    // Cross-origin with session cookie -> 403 (never falls back to guest)
    const badOrigin = await checkout.POST(
      new Request("http://shop.test/api/checkout", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          origin: "https://evil.test",
          cookie: "better-auth.session_token=abc",
          "idempotency-key": "k-2",
        },
        body: JSON.stringify({ items: [] }),
      }),
    );
    expect(badOrigin.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();

    // Same-origin with session cookie -> attaches server JWT
    const ok = await checkout.POST(
      new Request("http://shop.test/api/checkout", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          origin: "http://shop.test",
          cookie: "better-auth.session_token=abc",
          "idempotency-key": "k-3",
        },
        body: JSON.stringify({ items: [] }),
      }),
    );
    expect(ok.status).toBe(201);
    const [, init] = fetchMock.mock.calls[0];
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer cust-jwt");
    vi.unstubAllEnvs();
  });

  test("auth DB failure during signed-in checkout returns 502 so client preserves idempotency key", async () => {
    vi.stubEnv("BETTER_AUTH_URL", "http://shop.test");
    getToken.mockRejectedValue(new Error("pg down"));
    const res = await checkout.POST(
      new Request("http://shop.test/api/checkout", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          origin: "http://shop.test",
          cookie: "better-auth.session_token=abc",
          "idempotency-key": "k-4",
        },
        body: JSON.stringify({ items: [] }),
      }),
    );
    expect(res.status).toBe(502);
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllEnvs();
  });
});
