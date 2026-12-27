import type { ReactNode } from "react";

import { ReviewsProvider } from "@/components/reviews/reviews-context";

export default function ReviewsLayout({ children }: { children: ReactNode }) {
  return <ReviewsProvider>{children}</ReviewsProvider>;
}
