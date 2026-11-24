import type { CartLine } from "@/lib/cart";
import { quoteMatchesExactly } from "@/lib/checkout-outcome";
import type { CartQuote } from "@/lib/types";

export function compactSummary(quote: CartQuote | null, request?: CartLine[]) {
  const lines = request ?? quote?.lines;
  return {
    units: lines?.reduce((sum, line) => sum + line.quantity, 0) ?? null,
    total: quote && (!request || quoteMatchesExactly(request, quote)) ? quote.total : null,
  };
}
