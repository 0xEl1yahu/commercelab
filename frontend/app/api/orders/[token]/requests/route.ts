import { forwardJson, readJsonBody } from "@/lib/proxy";

export async function POST(request: Request, { params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const body = await readJsonBody(request);
  if (body instanceof Response) return body;
  const key = request.headers.get("idempotency-key");
  return forwardJson(`/orders/${encodeURIComponent(token)}/requests`, body,
    key ? { "Idempotency-Key": key } : undefined);
}
