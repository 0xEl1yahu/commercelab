import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { jwt, username } from "better-auth/plugins";
import { Pool } from "pg";

export type AuthEnv = { databaseUrl: string; secret: string; baseUrl: string };

// Relative imports only: scripts outside Next (the admin seeding script) load this file too.
// Both spellings of the loopback host: a browser on localhost must not be refused.
export function trustedOrigins(baseUrl: string): string[] {
  const swap = (from: string, to: string) => baseUrl.replace(`//${from}`, `//${to}`);
  return [...new Set([baseUrl, swap("127.0.0.1", "localhost"), swap("localhost", "127.0.0.1")])];
}

export function createAuth(env: AuthEnv, pool = new Pool({ connectionString: env.databaseUrl })) {
  return betterAuth({
    trustedOrigins: trustedOrigins(env.baseUrl),
    database: pool,
    secret: env.secret,
    baseURL: env.baseUrl,
    emailAndPassword: { enabled: true },
    user: {
      additionalFields: {
        role: {
          type: "string",
          required: false,
          defaultValue: "customer",
          input: false, // clients can never set or escalate role
          returned: true,
        },
      },
    },
    // Browser code must never obtain a token or enumerate usernames. disabledPaths is
    // checked only by the HTTP router, so server-side auth.api.getToken still works.
    disabledPaths: ["/token", "/is-username-available"],
    plugins: [
      username(),
      jwt({
        disableSettingJwtHeader: true, // no `set-auth-jwt` header on /get-session
        // Pin the signing algorithm: FastAPI verifies EdDSA only.
        jwks: { keyPairConfig: { alg: "EdDSA" } },
        jwt: {
          expirationTime: "15m",
          issuer: env.baseUrl,
          audience: env.baseUrl,
          definePayload: ({ user }) => ({
            sub: user.id,
            role: (user as { role?: string }).role ?? "customer",
            email: user.email,
          }),
        },
      }),
      nextCookies(),
    ],
  });
}

export type Auth = ReturnType<typeof createAuth>;
