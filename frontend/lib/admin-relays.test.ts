// The two admin relays in app/api/admin/*. They must answer plain 401s, never a
// redirect: EventSource and fetch cannot do anything useful with a sign-in page.

import { beforeEach, describe, expect, test, vi } from "vitest";

const getToken = vi.fn();

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ headers: async () => new Headers() }));
vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`REDIRECT ${url}`);
  },
}));
vi.mock("./auth", () => ({ getAuth: () => ({ api: { getToken } }) }));

const dashboard = await import("@/app/api/admin/dashboard/route");
const events = await import("@/app/api/admin/events/route");
const { APIError } = await import("better-auth/api");

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  getToken.mockReset();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

const signedIn = () => getToken.mockResolvedValue({ token: "jwt" });
const signedOut = () => getToken.mockRejectedValue(new APIError("UNAUTHORIZED"));

describe("GET /api/admin/dashboard", () => {
  test("no session is a 401 JSON answer, and the backend is not called", async () => {
    signedOut();
    const res = await dashboard.GET(new Request("http://shop.test/api/admin/dashboard?range=7d"));
    expect(res.status).toBe(401);
    expect(await res.json()).toEqual({ detail: "Sign in required" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("forwards category and range with the bearer token, and the answer unchanged", async () => {
    signedIn();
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
    signedIn();
    fetchMock.mockResolvedValue(Response.json({ detail: "Sign in required" }, { status: 401 }));
    const res = await dashboard.GET(new Request("http://shop.test/api/admin/dashboard"));
    expect(res.status).toBe(401);
  });

  test("an unreachable backend is a 502", async () => {
    signedIn();
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    const res = await dashboard.GET(new Request("http://shop.test/api/admin/dashboard"));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ detail: "upstream unavailable" });
  });
});

describe("GET /api/admin/events", () => {
  test("no session is a plain 401, not a redirect", async () => {
    signedOut();
    const res = await events.GET(new Request("http://shop.test/api/admin/events"));
    expect(res.status).toBe(401);
    expect(res.headers.get("location")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("a backend 401 becomes a plain 401", async () => {
    signedIn();
    fetchMock.mockResolvedValue(Response.json({ detail: "Sign in required" }, { status: 401 }));
    const res = await events.GET(new Request("http://shop.test/api/admin/events"));
    expect(res.status).toBe(401);
    expect(res.headers.get("content-type")).not.toBe("text/event-stream");
  });

  test("relays the stream with SSE headers, aborting upstream when the browser leaves", async () => {
    signedIn();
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
    signedIn();
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    const res = await events.GET(new Request("http://shop.test/api/admin/events"));
    expect(res.status).toBe(502);
  });
});

describe("staff mutation relays", () => {
  const relay = () => import("@/app/api/admin/refunds/[id]/retry/route");
  const context = () => ({ params: Promise.resolve({ id: "32" }) });
  const request = (origin: string) => new Request("http://shop.test/api/admin/refunds/32/retry", {
    method: "POST", headers: { origin, "content-type": "application/json" },
    body: JSON.stringify({ expected_attempt: 2 }),
  });

  test("a signed-out mutation returns 401", async () => {
    signedOut();
    expect((await (await relay()).POST(request("http://shop.test"), context())).status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("a signed-in cross-origin mutation never reaches FastAPI", async () => {
    vi.stubEnv("BETTER_AUTH_URL", "http://shop.test");
    signedIn();
    expect((await (await relay()).POST(request("https://other.test"), context())).status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllEnvs();
  });

  test("trusted loopback origins still have to match the request target", async () => {
    vi.stubEnv("BETTER_AUTH_URL", "http://127.0.0.1:3000");
    signedIn();
    const crossOrigin = new Request("http://localhost:3000/api/admin/refunds/32/retry", {
      method: "POST", headers: { origin: "http://127.0.0.1:3000", host: "localhost:3000" },
      body: '{"expected_attempt":2}',
    });
    expect((await (await relay()).POST(crossOrigin, context())).status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
    vi.unstubAllEnvs();
  });

  test.each([404, 409, 422])("preserves authenticated mutation errors (%i)", async (status) => {
    vi.stubEnv("BETTER_AUTH_URL", "http://shop.test");
    signedIn();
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
