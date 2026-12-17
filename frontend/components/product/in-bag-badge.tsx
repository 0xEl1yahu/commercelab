"use client";

import { useOptionalCart } from "@/components/cart/cart-provider";
import { cn } from "@/lib/utils";

/** Pure label for a product's quantity in the browser bag. Null when absent. */
export function inBagLabel(quantity: number): string | null {
  if (quantity <= 0) return null;
  return quantity === 1 ? "In bag" : `In bag (${quantity})`;
}

/**
 * Client-side indicator computed from localStorage cart state.
 * Renders nothing during SSR or when the product is not in the bag.
 */
export function InBagBadge({
  productId,
  className,
}: {
  productId: number;
  className?: string;
}) {
  const cart = useOptionalCart();
  const quantity = cart?.ready
    ? (cart.lines.find((line) => line.product_id === productId)?.quantity ?? 0)
    : 0;
  const label = inBagLabel(quantity);
  if (!label) return null;

  return (
    <span
      data-testid="in-bag-badge"
      className={cn(
        "inline-flex items-center rounded-pill bg-ink px-2.5 py-0.5 text-caption font-medium whitespace-nowrap text-white",
        className,
      )}
    >
      {label}
    </span>
  );
}
