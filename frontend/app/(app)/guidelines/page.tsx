import { Suspense } from "react";
import { Spinner } from "@/components/ui";
import { Guidelines } from "@/components/views/guidelines";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <Guidelines />
    </Suspense>
  );
}
