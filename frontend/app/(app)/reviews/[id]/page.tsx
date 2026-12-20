import { Suspense } from "react";
import { Spinner } from "@/components/ui";
import { ReviewDetailView } from "@/components/views/review-detail";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <ReviewDetailView />
    </Suspense>
  );
}
