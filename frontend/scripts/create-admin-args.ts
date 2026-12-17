export type AdminArgs = { username: string; email: string };

export const PASSWORD_ARG_MESSAGE =
  "Pass the password through the prompt or ADMIN_PASSWORD, never as an argument.";

export function parseArgs(
  argv: string[],
  env: Record<string, string | undefined> = {},
): AdminArgs {
  let username = (env.ADMIN_USERNAME ?? "").trim();
  let email = (env.ADMIN_EMAIL ?? "").trim();
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    const eq = arg.indexOf("=");
    const flag = eq === -1 ? arg : arg.slice(0, eq);
    const inline = eq === -1 ? undefined : arg.slice(eq + 1);
    const value = () => (inline !== undefined ? inline : (argv[++i] ?? ""));
    if (flag === "--password") throw new Error(PASSWORD_ARG_MESSAGE);
    else if (flag === "--username") username = value().trim();
    else if (flag === "--email") email = value().trim();
    else throw new Error(`Unknown argument: ${flag}`);
  }
  if (!username) throw new Error("Missing --username <name> (or ADMIN_USERNAME in .env).");
  return { username, email: email || `${username}@staff.commercelab.invalid` };
}
