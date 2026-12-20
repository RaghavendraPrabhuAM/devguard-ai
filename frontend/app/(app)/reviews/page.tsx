import { Suspense } from "react";
import { Spinner } from "@/components/ui";
import { Reviews } from "@/components/views/reviews";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <Reviews />
    </Suspense>
  );
}
