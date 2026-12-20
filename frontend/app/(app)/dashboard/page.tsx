import { Suspense } from "react";
import { Spinner } from "@/components/ui";
import { Dashboard } from "@/components/views/dashboard";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <Dashboard />
    </Suspense>
  );
}
