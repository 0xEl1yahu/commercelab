"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

/** True for /admin and everything under it (not /administrator). */
export function isAdminPath(pathname: string | null): boolean {
  return pathname === "/admin" || (pathname?.startsWith("/admin/") ?? false);
}

/** Renders its children on shop pages only: the admin area has no shop footer or bag drawer. */
export function ShopOnly({ children }: { children: ReactNode }) {
  return isAdminPath(usePathname()) ? null : children;
}
