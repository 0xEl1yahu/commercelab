import { beforeEach, describe, expect, it, vi } from "vitest";

const getToken = vi.fn();
const redirect = vi.fn((url: string) => {
  throw new Error(`REDIRECT ${url}`);
});

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ headers: async () => new Headers() }));
vi.mock("next/navigation", () => ({ redirect }));
vi.mock("./auth", () => ({ getAuth: () => ({ api: { getToken, getSession: vi.fn() } }) }));

const { adminGet } = await import("./admin-api");
const { ApiError } = await import("./api");
const { APIError } = await import("better-auth/api");

beforeEach(() => {
  getToken.mockReset();
  redirect.mockClear();
  vi.unstubAllGlobals();
});

describe("adminGet", () => {
  it("throws ApiError(401), without redirecting, when the backend refuses a valid session's token", async () => {
    getToken.mockResolvedValue({ token: "jwt" });
    vi.stubGlobal("fetch", async () => Response.json({ detail: "Sign in required" }, { status: 401 }));
    const failure = await adminGet("/admin/dashboard").catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(ApiError);
    expect((failure as InstanceType<typeof ApiError>).status).toBe(401);
    expect(redirect).not.toHaveBeenCalled();
  });

  it("redirects to sign-in when there is no session", async () => {
    getToken.mockRejectedValue(new APIError("UNAUTHORIZED"));
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    await expect(adminGet("/admin/dashboard")).rejects.toThrow("REDIRECT /admin/sign-in");
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("rethrows other token failures instead of redirecting", async () => {
    getToken.mockRejectedValue(new Error("database down"));
    await expect(adminGet("/admin/dashboard")).rejects.toThrow("database down");
    expect(redirect).not.toHaveBeenCalled();
  });
});
