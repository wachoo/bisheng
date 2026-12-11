import type { DeliveryCategory, DeliveryPage } from "@/controllers/API/companyProduction";

export const deliveryTypeLabels = new Map<DeliveryCategory | null, string>([
  ["word", "delivery.word"],
  ["spreadsheet", "delivery.spreadsheet"],
  ["presentation", "delivery.presentation"],
  ["pdf", "delivery.pdf"],
  ["document", "productionDocument"],
  ["image", "productionImage"],
  ["page", "productionPage"],
  ["archive", "delivery.archive"],
  ["other", "productionOther"],
  [null, "delivery.unknown_type"],
]);

export function countDeliveryTypes(rows: DeliveryPage["categories"]) {
  const counts = new Map<DeliveryCategory | null, number>();
  for (const { category, count } of rows) {
    const key = deliveryTypeLabels.has(category) ? category : null;
    counts.set(key, (counts.get(key) ?? 0) + count);
  }
  return counts;
}
