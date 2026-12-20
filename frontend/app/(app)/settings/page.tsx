import { Suspense } from "react";
import { Spinner } from "@/components/ui";
import { Settings } from "@/components/views/settings";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <Settings />
    </Suspense>
  );
}
