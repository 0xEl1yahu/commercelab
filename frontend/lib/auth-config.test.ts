import { describe, expect, it } from "vitest";

import { createAuth } from "./auth-config";

// The Pool connects lazily, and disabled paths are answered before any query. Sign-up
// refusal and the missing set-auth-jwt header need a database: checked by hand (task 8 report).
const auth = createAuth({
  databaseUrl: "postgresql://nobody@127.0.0.1:1/none",
  secret: "test-secret-test-secret-test-secret-1234",
  baseUrl: "http://127.0.0.1:3999",
});

function call(path: string, method: "GET" | "POST") {
  return auth.handler(
    new Request(`http://127.0.0.1:3999/api/auth${path}`, {
      method,
      headers: { "content-type": "application/json", origin: "http://127.0.0.1:3999" },
      body: method === "POST" ? "{}" : undefined,
    }),
  );
}

describe("trusted origins", () => {
  it("trusts both loopback spellings", async () => {
    const ctx = await auth.$context;
    expect(ctx.trustedOrigins).toEqual(
      expect.arrayContaining(["http://127.0.0.1:3999", "http://localhost:3999"]),
    );
  });
});

describe("auth endpoints exposed to the browser", () => {
  it("hides the token endpoint", async () => {
    expect((await call("/token", "GET")).status).toBe(404);
  });

  it("hides username enumeration", async () => {
    expect((await call("/is-username-available", "POST")).status).toBe(404);
  });

  it("hides the email sign-in", async () => {
    expect((await call("/sign-in/email", "POST")).status).toBe(404);
  });
});
