import { forwardJson } from "@/lib/proxy";

export async function POST(_request: Request, { params }: { params: Promise<{ token: string; id: string }> }) {
  const { token, id } = await params;
  return forwardJson(`/orders/${encodeURIComponent(token)}/requests/${encodeURIComponent(id)}/withdraw`, {});
}
