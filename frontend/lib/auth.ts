import "server-only";
import { Pool } from "pg";
import { type Auth, createAuth } from "./auth-config";

function required(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set; the admin sign-in cannot start without it.`);
  return value;
}

let instance: Auth | undefined;
let pool: Pool | undefined;

function authPool() {
  return pool ??= new Pool({ connectionString: required("DATABASE_URL") });
}

export async function adminNames(ids: string[]): Promise<Record<string, string>> {
  if (ids.length === 0) return {};
  const result = await authPool().query<{ id: string; display_name: string }>(
    'SELECT id, coalesce("displayUsername", "username", "name") AS display_name FROM auth."user" WHERE id = ANY($1)',
    [[...new Set(ids)]],
  );
  return Object.fromEntries(result.rows.map(({ id, display_name }) => [id, display_name]));
}

// Built on first use, not at import: `next build` evaluates modules without runtime env.
export function getAuth(): Auth {
  instance ??= createAuth({
    databaseUrl: required("DATABASE_URL"),
    secret: required("BETTER_AUTH_SECRET"),
    baseUrl: required("BETTER_AUTH_URL"),
  }, authPool());
  return instance;
}
