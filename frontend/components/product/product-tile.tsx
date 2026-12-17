import Link from "next/link";

import { formatGBP } from "@/lib/money";
import type { ProductCard, ProductPage } from "@/lib/types";
import { cn } from "@/lib/utils";

import { InBagBadge } from "./in-bag-badge";
import { ProductImage } from "./product-image";
import { StockBadge } from "./stock-badge";

type Props = {
  product: ProductCard;
  comparisonSpec?: ProductPage["items"][number]["comparison_spec"];
  /** Passed to the image; the default suits a 4-up desktop, 2-up mobile grid. */
  sizes?: string;
  priority?: boolean;
};

/**
 * A product in a grid: a pale-grey (surface), 16px-rounded tile linking to /p/{slug},
 * so it stays visible on a white page. The photo fills the top of the tile edge to
 * edge (4:3, object-cover), clipped to the tile's rounded corners; brand, name, price
 * and stock sit below. With no photo, the frame takes a slightly deeper grey so it
 * still reads as a frame. Out-of-stock tiles dim the photo to 45%.
 */
export function ProductTile({
  product,
  comparisonSpec,
  sizes = "(min-width: 1024px) 280px, (min-width: 768px) 33vw, 50vw",
  priority = false,
}: Props) {
  const brand = product.brand.trim();
  const soldOut = product.stock_status === "out_of_stock";

  return (
    <Link
      href={`/p/${product.slug}`}
      data-testid="product-tile"
      className="group flex h-full flex-col overflow-hidden rounded-tile bg-surface outline-offset-4"
    >
      <div
        className={cn(
          "relative [&_[data-fallback=true]]:bg-line/60",
          soldOut && "opacity-45",
        )}
      >
        <ProductImage image={product.image} sizes={sizes} priority={priority} />
        <InBagBadge productId={product.id} className="absolute top-2.5 right-2.5" />
      </div>
      <div className="flex flex-1 flex-col gap-1 px-3 pt-3 pb-3.5 sm:px-4 sm:pb-4">
        {brand ? <p className="text-caption text-muted">{brand}</p> : null}
        <h3 className="text-callout font-semibold tracking-[-0.01em] text-ink text-pretty group-hover:underline group-hover:decoration-ink/30 group-hover:underline-offset-4">
          {product.name}
        </h3>
        {comparisonSpec && (
          <p className="text-footnote text-ink-2">{comparisonSpec.label}: {comparisonSpec.value}</p>
        )}
        <div className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-1 pt-2">
          <span className="text-callout tabular-nums text-ink">{formatGBP(product.price)}</span>
          <StockBadge status={product.stock_status} left={product.stock_left} />
        </div>
      </div>
    </Link>
  );
}
