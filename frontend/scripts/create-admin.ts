// Creates a staff account for the admin dashboard.
//   npm run create-admin -- --username <name> [--email <email>]
// The password comes from ADMIN_PASSWORD or a hidden prompt (asked twice), never from argv.
// DATABASE_URL must point at the auth schema, e.g. postgresql://commercelab_auth@localhost/commercelab.
// BETTER_AUTH_SECRET and BETTER_AUTH_URL are optional here: hashing a password and inserting rows
// need neither, so harmless placeholders are passed to createAuth when they are unset.
import path from "node:path";
import type { Pool } from "pg";

import { createAuth } from "../lib/auth-config.ts";
import { parseArgs } from "./create-admin-args.ts";

const MIN_PASSWORD = 12;

function readHidden(question: string): Promise<string> {
  const { stdin, stderr } = process;
  return new Promise((resolve, reject) => {
    stderr.write(question);
    let buf = "";
    const done = (fn: () => void) => {
      stdin.setRawMode(false);
      stdin.pause();
      stdin.off("data", onData);
      stderr.write("\n");
      fn();
    };
    const onData = (chunk: Buffer) => {
      for (const ch of chunk.toString("utf8")) {
        if (ch === "\r" || ch === "\n" || ch === "\u0004")
          return done(() => resolve(buf));
        if (ch === "\u0003") return done(() => reject(new Error("Cancelled.")));
        if (ch === "\u007f" || ch === "\b") buf = buf.slice(0, -1);
        else buf += ch;
      }
    };
    stdin.setRawMode(true);
    stdin.resume();
    stdin.on("data", onData);
  });
}

async function getPassword(): Promise<string> {
  const fromEnv = process.env.ADMIN_PASSWORD;
  let password: string;
  if (fromEnv !== undefined && fromEnv !== "") {
    password = fromEnv;
  } else {
    if (!process.stdin.isTTY) {
      throw new Error(
        "Set ADMIN_PASSWORD, or run in a terminal to be prompted.",
      );
    }
    password = await readHidden("Password: ");
    if (password !== (await readHidden("Repeat password: "))) {
      throw new Error("Passwords do not match.");
    }
  }
  if (password.length < MIN_PASSWORD) {
    throw new Error(`Password must be at least ${MIN_PASSWORD} characters.`);
  }
  return password;
}

async function main() {
  try {
    process.loadEnvFile(path.resolve(import.meta.dirname, "../../.env"));
  } catch {
    // Root .env is optional; process.env still supplies overrides.
  }
  const { username, email } = parseArgs(process.argv.slice(2), process.env);
  const password = await getPassword();
  const databaseUrl = process.env.DATABASE_URL;
  if (!databaseUrl) throw new Error("DATABASE_URL is not set.");

  const auth = createAuth({
    databaseUrl,
    secret:
      process.env.BETTER_AUTH_SECRET ||
      "create-admin-placeholder-secret-0123456789",
    baseUrl: process.env.BETTER_AUTH_URL || "http://127.0.0.1:3000",
  });
  const pool = auth.options.database as Pool;
  try {
    const ctx = await auth.$context;
    const existing = await pool.query(
      `SELECT 1 FROM "user" WHERE username = $1 OR lower(email) = lower($2) LIMIT 1`,
      [username.toLowerCase(), email],
    );
    if (existing.rowCount)
      throw new Error(`User "${username}" (or that email) already exists.`);
    const hash = await ctx.password.hash(password);
    const user = await ctx.internalAdapter.createUser(
      {
        name: username,
        email,
        username: username.toLowerCase(),
        displayUsername: username,
        emailVerified: true,
      },
      { method: "admin" },
    );
    await pool.query('UPDATE "user" SET "role" = $1 WHERE id = $2', ["admin", user.id]);
    await ctx.internalAdapter.linkAccount({
      userId: user.id,
      providerId: "credential",
      accountId: user.id,
      password: hash,
    });
    console.log(`Created admin "${username}" <${email}>.`);
  } finally {
    await pool.end();
  }
}

main().catch((err: unknown) => {
  console.error(
    `create-admin: ${err instanceof Error ? err.message : String(err)}`,
  );
  process.exit(1);
});
