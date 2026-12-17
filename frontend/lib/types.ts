// Names for the API's shapes, over the types generated from the committed
// openapi.json (`npm run gen:api`). Never hand-write an API shape: if one is missing
// or wrong, the contract is fixed in commercelab/api/models.py and regenerated.

import type { components } from "./api-types";

type Schemas = components["schemas"];

export type ProductCard = Schemas["ProductCardOut"];
export type ProductDetail = Schemas["ProductDetailOut"];
export type ProductPage = Schemas["ProductPage"];
export type Category = Schemas["CategoryOut"];
export type Collection = Schemas["CollectionOut"];
export type CollectionDetail = Schemas["CollectionDetailOut"];
export type CartQuote = Schemas["CartQuoteOut"];
export type CartLineQuote = Schemas["CartLineOut"];
export type Order = Schemas["CustomerOrderOut"];
export type CheckoutOrder = Schemas["CheckoutOut"];
export type AccountOrderSummary = Schemas["AccountOrderSummaryOut"];
export type AccountOrders = Schemas["AccountOrdersOut"];
export type CustomerRefund = Schemas["CustomerRefundOut"];
export type AdminOrder = Schemas["AdminOrderOut"];
export type AdminRequest = Schemas["AdminRequestOut"];
export type AftercareQueue = Schemas["AftercareQueue"];
export type CheckoutRequest = Schemas["CheckoutRequest"];
export type InsufficientStock = Schemas["InsufficientStockOut"];
export type Image = Schemas["ImageOut"];

// The admin dashboard (GET /admin/dashboard, via /api/admin/dashboard).
export type Dashboard = Schemas["DashboardOut"];
export type DashboardRange = Dashboard["range"];
export type SeriesPoint = Schemas["SeriesPointOut"];
export type CategoryShare = Schemas["CategoryShareOut"];
export type StockRow = Schemas["StockRowOut"];
export type PaymentsCard = Schemas["PaymentsCardOut"];
export type LatestOrder = Schemas["LatestOrderOut"];

// Admin insights (GET /admin/insights).
export type Insights = Schemas["InsightsOut"];
export type Forecast = Schemas["ForecastOut"];
export type SupplyChain = Schemas["SupplyChainOut"];
export type Rfm = Schemas["RfmOut"];
export type BasketAffinityPair = Schemas["BasketAffinityPairOut"];
