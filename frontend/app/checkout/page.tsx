import type { Metadata } from "next";
import { unstable_rethrow } from "next/navigation";

import { CheckoutForm } from "@/components/checkout/checkout-form";
import { authenticatedGet, getSession } from "@/lib/admin-api";
import type { AccountOrders } from "@/lib/types";

export const metadata: Metadata = {
  title: "Checkout",
  robots: { index: false, follow: false },
};
export const dynamic = "force-dynamic";

async function loadInitialContact(): Promise<{ name: string; email: string; phone: string } | undefined> {
  try {
    const session = await getSession();
    if (!session) return undefined;
    let phone = "";
    try {
      const profile = await authenticatedGet<AccountOrders>("/me/orders", { limit: "0" }, "/checkout");
      phone = profile.phone ?? "";
    } catch (error) {
      unstable_rethrow(error);
      // Graceful fallback: still prefill name and email from the session.
    }
    return {
      name: session.user.name ?? "",
      email: session.user.email ?? "",
      phone,
    };
  } catch (error) {
    unstable_rethrow(error);
    return undefined;
  }
}

export default async function CheckoutPage() {
  const initialContact = await loadInitialContact();
  return <CheckoutForm initialContact={initialContact} />;
}
