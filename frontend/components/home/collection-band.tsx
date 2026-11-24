import { ProductTile } from "@/components/product/product-tile";
import type { CollectionDetail } from "@/lib/types";
import { cn } from "@/lib/utils";

type Props = {
  collection: CollectionDetail;
  /**
   * "grid": every product, up to 4 per row on desktop and 2 on mobile (Featured).
   * "row": the first 3 products, 3 up on desktop and a swipeable row on mobile.
   */
  layout: "grid" | "row";
};

const featuredLayouts = [
  { columns: "grid-cols-1", sizes: "(min-width: 1180px) 1180px, 100vw" },
  { columns: "grid-cols-2", sizes: "(min-width: 1180px) 570px, 50vw" },
  { columns: "grid-cols-2 md:grid-cols-3", sizes: "(min-width: 1180px) 370px, (min-width: 768px) 33vw, 50vw" },
  { columns: "grid-cols-2 md:grid-cols-4", sizes: "(min-width: 1180px) 275px, (min-width: 768px) 25vw, 50vw" },
];

/**
 * A collection as a band of product tiles. Always on white: the tiles are pale-grey
 * cards, so they need a white ground to read as cards.
 */
export function CollectionBand({ collection, layout }: Props) {
  const id = `collection-${collection.slug}`;
  const products = layout === "row" ? collection.products.slice(0, 3) : collection.products;

  if (products.length === 0) return null;

  const featured = featuredLayouts[Math.min(products.length, featuredLayouts.length) - 1];
  const description = collection.description.trim();

  return (
    <section aria-labelledby={id} className="bg-white pt-14 md:pt-20">
      <div className="shop-container">
        <div className="mb-6 md:mb-8">
          <h2 id={id} className="headline text-title-2 md:text-title-1">
            {collection.title}
          </h2>
          {description ? (
            <p className="mt-2 max-w-[52ch] text-body text-pretty text-muted">{description}</p>
          ) : null}
        </div>

        <ul
          className={cn(
            layout === "grid" && ["grid gap-3 md:gap-5", featured.columns],
            layout === "row" &&
              "-mx-4 flex snap-x snap-mandatory scroll-px-4 gap-3 overflow-x-auto px-4 pb-1 [scrollbar-width:none] md:mx-0 md:grid md:grid-cols-3 md:gap-5 md:overflow-visible md:px-0 [&::-webkit-scrollbar]:hidden",
          )}
        >
          {products.map((product) => (
            <li
              key={product.id}
              className={cn(layout === "row" && "w-[78%] shrink-0 snap-start md:w-auto")}
            >
              <ProductTile
                product={product}
                sizes={
                  layout === "grid"
                    ? featured.sizes
                    : "(min-width: 1180px) 370px, (min-width: 768px) 33vw, 78vw"
                }
              />
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
