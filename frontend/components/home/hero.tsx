import Link from "next/link";

import { ProductImage } from "@/components/product/product-image";
import { StockBadge } from "@/components/product/stock-badge";
import { Button } from "@/components/ui/button";
import { formatGBP } from "@/lib/money";
import type { ProductDetail } from "@/lib/types";

export function Hero({ product }: { product: ProductDetail }) {
  return (
    <section aria-labelledby="hero-title" className="border-b border-line bg-background">
      <div className="shop-container grid gap-6 py-8 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] md:items-center md:gap-8 md:py-12 lg:gap-14 lg:py-16">
        <div className="min-w-0 [overflow-wrap:anywhere]">
          <p className="mb-3 text-callout text-muted">
            {product.brand.trim() || product.category_title}
          </p>
          <h1 id="hero-title" className="headline max-w-[14ch] text-title-1 md:text-headline">
            {product.name}
          </h1>
          {product.tagline.trim() && (
            <p className="mt-4 max-w-[34ch] text-body text-ink-2">{product.tagline}</p>
          )}
          <div className="mt-5">
            <StockBadge status={product.stock_status} left={product.stock_left} />
          </div>
          <Button asChild size="lg" className="mt-4 h-auto min-h-12 max-w-full py-2 text-center whitespace-normal tabular-nums">
            <Link href={`/p/${product.slug}`}>View product · {formatGBP(product.price)}</Link>
          </Button>
        </div>
        <div data-testid="hero-image" className="overflow-hidden rounded-panel bg-surface">
          <ProductImage frame="hero" image={product.images[0] ?? product.image} sizes="(min-width: 1180px) 650px, (min-width: 768px) 57vw, 100vw" priority />
        </div>
      </div>
    </section>
  );
}
