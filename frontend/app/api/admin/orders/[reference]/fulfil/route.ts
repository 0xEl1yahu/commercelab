import { relayAdminMutation } from "@/lib/admin-api";

export async function POST(request: Request, { params }: { params: Promise<{ reference: string }> }) {
  const { reference } = await params;
  return relayAdminMutation(request, `/admin/orders/${encodeURIComponent(reference)}/fulfil`);
}
