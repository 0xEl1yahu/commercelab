import "server-only";
import { type Auth, createAuth } from "./auth-config";

function required(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set; the admin sign-in cannot start without it.`);
  return value;
}

let instance: Auth | undefined;

// Built on first use, not at import: `next build` evaluates modules without runtime env.
export function getAuth(): Auth {
  instance ??= createAuth({
    databaseUrl: required("DATABASE_URL"),
    secret: required("BETTER_AUTH_SECRET"),
    baseUrl: required("BETTER_AUTH_URL"),
  });
  return instance;
}
