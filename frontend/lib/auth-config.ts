import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { jwt, username } from "better-auth/plugins";
import { Pool } from "pg";

export type AuthEnv = { databaseUrl: string; secret: string; baseUrl: string };

// Relative imports only: scripts outside Next (the admin seeding script) load this file too.
export function createAuth(env: AuthEnv) {
  return betterAuth({
    database: new Pool({ connectionString: env.databaseUrl }),
    secret: env.secret,
    baseURL: env.baseUrl,
    emailAndPassword: { enabled: true, disableSignUp: true },
    // Browser code must never obtain a token or enumerate usernames. disabledPaths is
    // checked only by the HTTP router, so server-side auth.api.getToken still works.
    disabledPaths: ["/token", "/is-username-available", "/sign-in/email"],
    plugins: [
      username(),
      jwt({
        disableSettingJwtHeader: true, // no `set-auth-jwt` header on /get-session
        // Pin the signing algorithm: FastAPI verifies EdDSA only.
        jwks: { keyPairConfig: { alg: "EdDSA" } },
        jwt: { expirationTime: "15m", issuer: env.baseUrl, audience: env.baseUrl },
      }),
      nextCookies(),
    ],
  });
}

export type Auth = ReturnType<typeof createAuth>;
