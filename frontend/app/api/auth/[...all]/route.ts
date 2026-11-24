// Better Auth's own endpoints (sign-in, sign-out, session, token, jwks). The auth
// instance is built on first request, so `next build` needs no runtime env.

import { toNextJsHandler } from "better-auth/next-js";

import { getAuth } from "@/lib/auth";

export const dynamic = "force-dynamic";

const handler = () => toNextJsHandler(getAuth());

export const GET = (request: Request) => handler().GET(request);
export const POST = (request: Request) => handler().POST(request);
