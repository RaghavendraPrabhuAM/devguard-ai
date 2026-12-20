import { Suspense } from "react";
import { Spinner } from "@/components/ui";
import { Repositories } from "@/components/views/repositories";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <Repositories />
    </Suspense>
  );
}
