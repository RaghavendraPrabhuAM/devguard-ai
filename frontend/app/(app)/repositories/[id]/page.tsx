import { Suspense } from "react";
import { Spinner } from "@/components/ui";
import { RepositoryDetail } from "@/components/views/repository-detail";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <RepositoryDetail />
    </Suspense>
  );
}
