import { beforeEach, describe, expect, it, vi } from "vitest";

const getToken = vi.fn();
const getSession = vi.fn();
const redirect = vi.fn((url: string) => {
  throw new Error(`REDIRECT ${url}`);
});
const forbidden = vi.fn(() => {
  throw new Error("FORBIDDEN 403");
});

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ headers: async () => new Headers() }));
vi.mock("next/navigation", () => ({ redirect, forbidden }));
vi.mock("./auth", () => ({ getAuth: () => ({ api: { getToken, getSession } }) }));

const { adminGet, authenticatedGet, requireAdminSession } = await import("./admin-api");
const { ApiError } = await import("./api");
const { APIError } = await import("better-auth/api");

const ADMIN_SESSION = { user: { id: "admin-1", role: "admin", name: "Admin", email: "a@x.test" } };
const CUSTOMER_SESSION = { user: { id: "cust-1", role: "customer", name: "Cust", email: "c@x.test" } };

beforeEach(() => {
  getToken.mockReset();
  getSession.mockReset();
  redirect.mockClear();
  forbidden.mockClear();
  vi.unstubAllGlobals();
});

describe("requireAdminSession", () => {
  it("redirects to /sign-in?next=%2Fadmin when there is no session (and preserves custom nextPath)", async () => {
    getSession.mockResolvedValue(null);
    await expect(requireAdminSession()).rejects.toThrow("REDIRECT /sign-in?next=%2Fadmin");
    await expect(requireAdminSession("/admin/insights")).rejects.toThrow(
      "REDIRECT /sign-in?next=%2Fadmin%2Finsights",
    );
    expect(forbidden).not.toHaveBeenCalled();
  });

  it("calls forbidden() (HTTP 403) when a customer session visits /admin", async () => {
    getSession.mockResolvedValue(CUSTOMER_SESSION);
    await expect(requireAdminSession()).rejects.toThrow("FORBIDDEN 403");
    expect(redirect).not.toHaveBeenCalled();
  });

  it("returns the session for an admin", async () => {
    getSession.mockResolvedValue(ADMIN_SESSION);
    await expect(requireAdminSession()).resolves.toEqual(ADMIN_SESSION);
  });
});

describe("adminGet", () => {
  it("throws ApiError(401), without redirecting, when the backend refuses a valid admin session's token", async () => {
    getSession.mockResolvedValue(ADMIN_SESSION);
    getToken.mockResolvedValue({ token: "jwt" });
    vi.stubGlobal("fetch", async () => Response.json({ detail: "Sign in required" }, { status: 401 }));
    const failure = await adminGet("/admin/dashboard").catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(ApiError);
    expect((failure as InstanceType<typeof ApiError>).status).toBe(401);
    expect(redirect).not.toHaveBeenCalled();
  });

  it("forbids a customer session before minting any token or calling FastAPI", async () => {
    getSession.mockResolvedValue(CUSTOMER_SESSION);
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    await expect(adminGet("/admin/dashboard")).rejects.toThrow("FORBIDDEN 403");
    expect(getToken).not.toHaveBeenCalled();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("redirects to sign-in when there is no session", async () => {
    getSession.mockResolvedValue(null);
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    await expect(adminGet("/admin/dashboard")).rejects.toThrow("REDIRECT /sign-in?next=%2Fadmin");
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("rethrows other token failures instead of redirecting", async () => {
    getSession.mockResolvedValue(ADMIN_SESSION);
    getToken.mockRejectedValue(new Error("database down"));
    await expect(adminGet("/admin/dashboard")).rejects.toThrow("database down");
    expect(redirect).not.toHaveBeenCalled();
  });
});

describe("authenticatedGet", () => {
  it("allows customer sessions to fetch /me/orders", async () => {
    getSession.mockResolvedValue(CUSTOMER_SESSION);
    getToken.mockResolvedValue({ token: "cust-jwt" });
    vi.stubGlobal("fetch", async () =>
      Response.json({ phone: null, items: [], total: 0, limit: 20, offset: 0 }),
    );
    const data = await authenticatedGet<{ total: number }>("/me/orders");
    expect(data.total).toBe(0);
  });

  it("redirects unauthenticated users to /sign-in", async () => {
    getSession.mockResolvedValue(null);
    getToken.mockRejectedValue(new APIError("UNAUTHORIZED"));
    await expect(authenticatedGet("/me/orders", undefined, "/account")).rejects.toThrow(
      "REDIRECT /sign-in?next=%2Faccount",
    );
  });
});
