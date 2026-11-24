import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test, vi } from "vitest";

import ProductPage, { generateMetadata } from "@/app/p/[slug]/page";
import { CartProvider } from "@/components/cart/cart-provider";
import { OrderSummary } from "@/components/checkout/order-summary";
import { CategoryStrip } from "@/components/home/category-strip";
import { CollectionBand } from "@/components/home/collection-band";
import { apiGet } from "@/lib/api";
import type { ProductDetail } from "@/lib/types";

vi.mock("@/lib/api", () => ({
  apiGet: vi.fn(),
  notFoundOn404: (request: Promise<ProductDetail>) => request,
}));

const legacy: ProductDetail = {
  id: 1, sku: "KB-1", slug: "keyboard", name: "Keyboard",
  category: "keyboards", category_title: "Keyboards", brand: "  ", tagline: "",
  description: "\n", specs: [], stock_status: "in_stock", stock_left: null,
  image: null, images: [], price: "55.00", vat_included: "9.17",
};

async function productView(product: ProductDetail) {
  vi.mocked(apiGet).mockResolvedValue(product);
  const props = { params: Promise.resolve({ slug: product.slug }) };
  const metadata = await generateMetadata(props);
  const page = await ProductPage(props);
  return { metadata, html: renderToStaticMarkup(createElement(CartProvider, null, page)) };
}

test("a legacy product starts with its name and has no empty detail row", async () => {
  const { metadata, html } = await productView(legacy);
  expect(metadata.title).toBe("Keyboard");
  expect(metadata.description).toBeUndefined();
  expect(html).not.toMatch(/<p[^>]*>\s*<\/p>/);
  expect(html).not.toMatch(/About this|Specifications|lg:row-span-2/);
});

test("a populated product shows its brand, metadata, description and complete spec rows", async () => {
  const { metadata, html } = await productView({
    ...legacy, brand: "Halden", tagline: "Wireless keyboard", description: "Quiet keys.",
    specs: [{ label: "Layout", value: "UK" }, { label: "Width", value: " " }],
  });
  expect(metadata).toMatchObject({ title: "Halden Keyboard", description: "Wireless keyboard" });
  for (const copy of ["Halden", "About this", "Quiet keys.", "Specifications", "Layout", "UK"]) {
    expect(html).toContain(copy);
  }
  expect(html).not.toContain("Width");
});

test("a featured collection omits empty copy from its heading and tiles", () => {
  const collection = { slug: "featured", title: "Featured", description: " ", products: [legacy] };
  const html = renderToStaticMarkup(createElement(CollectionBand, { collection, layout: "grid" }));
  expect(html).not.toMatch(/<p[^>]*>\s*<\/p>/);
  expect(html).toContain("Keyboard");
  expect(renderToStaticMarkup(createElement(CollectionBand, {
    collection: { ...collection, products: [] }, layout: "grid",
  }))).toBe("");
});

test("category links omit blank descriptions and keep their names", () => {
  const html = renderToStaticMarkup(createElement(CategoryStrip, {
    categories: [{ slug: "keyboards", title: "Keyboards", description: " " }],
  }));
  expect(html).toContain("Keyboards");
  expect(html).not.toMatch(/<span[^>]*>\s*<\/span>/);
});

test("checkout renders the quoted product and price without a blank brand", () => {
  const html = renderToStaticMarkup(createElement(OrderSummary, {
    quote: {
      lines: [{ product: legacy, quantity: 1, requested: 1, limited: false, line_total: legacy.price }],
      delivery: "0.00", removed: [], subtotal: legacy.price, total: legacy.price, vat_included: legacy.vat_included,
    },
    stale: false, notices: {}, stockWarning: null, canRemove: true, onRemove: vi.fn(),
  }));
  expect(html).toContain("Keyboard");
  expect(html).toContain("£55.00");
  expect(html).not.toMatch(/<p[^>]*>\s*<\/p>/);
});

test.each([
  [1, "grid-cols-1"],
  [2, "grid-cols-2"],
  [3, "md:grid-cols-3"],
  [4, "md:grid-cols-4"],
  [8, "md:grid-cols-4"],
] as const)("the Featured grid fits %i products", (count, desktopColumns) => {
  const products = Array.from({ length: count }, (_, i) => ({ ...legacy, id: i + 1 }));
  const html = renderToStaticMarkup(createElement(CollectionBand, {
    collection: { slug: "featured", title: "Featured", description: "", products },
    layout: "grid",
  }));
  const gridClasses = html.match(/<ul class="([^"]+)"/)?.[1].split(" ") ?? [];
  expect(gridClasses.filter((token) => token.startsWith("md:grid-cols-"))).toEqual(
    count > 2 ? [desktopColumns] : [],
  );
  expect(gridClasses).toContain(count === 1 ? "grid-cols-1" : "grid-cols-2");
});

test("keyboard tile shows only its supplied comparison fact", async () => {
  const { ProductTile } = await import("./product-tile");
  const render = (comparisonSpec?: { label: string; value: string }) =>
    renderToStaticMarkup(createElement(ProductTile, { product: legacy, comparisonSpec }));
  expect(render({ label: "Layout", value: "ISO" })).toMatch(/Keyboard<\/h3>.*Layout.*ISO.*£55/);
  expect(render()).not.toContain("Layout");
});

test("sparse spotlight shows its category and the responsive fallback", async () => {
  const { Hero } = await import("../home/hero");
  const html = renderToStaticMarkup(createElement(Hero, { product: legacy }));
  expect(html).toContain("Keyboards");
  expect(html).toContain('data-fallback="true"');
  expect(html).toContain("aspect-video md:aspect-[4/3]");
  expect(html).not.toMatch(/<p[^>]*>\s*<\/p>/);
});

test("an empty spotlight still renders the category navigation", async () => {
  const { default: Home } = await import("@/app/page");
  vi.mocked(apiGet).mockImplementation(async (path) => path === "/categories" ?
    [{ slug: "keyboards", title: "Keyboards", description: "" }] :
    { title: "Collection", slug: "collection", description: "", products: [] });
  const html = renderToStaticMarkup(await Home());
  expect(html).not.toContain("hero-title");
  expect(html).toContain("Shop by category");
});
