"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

export function DashboardHeaderTitle() {
  const pathname = usePathname();
  const isReviews = pathname === "/reviews" || pathname.startsWith("/reviews/");
  return (
    <span className="text-sm text-muted-foreground">
      {isReviews ? "garmrr reviews" : "somnia admin"}
    </span>
  );
}

export function DashboardMainFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const isReviews = pathname === "/reviews" || pathname.startsWith("/reviews/");
  return (
    <div
      className={
        isReviews
          ? "mx-auto w-full max-w-[1540px] px-4 py-4 sm:px-6"
          : "mx-auto w-full max-w-6xl px-6 py-8"
      }
    >
      {children}
    </div>
  );
}
