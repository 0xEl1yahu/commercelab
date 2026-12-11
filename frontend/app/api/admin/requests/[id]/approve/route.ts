import { relayAdminMutation } from "@/lib/admin-api";

export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return relayAdminMutation(request, `/admin/requests/${encodeURIComponent(id)}/approve`);
}
