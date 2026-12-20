"use client";

import { useState } from "react";
import { useApi } from "@/lib/hooks";
import { api } from "@/services/api";
import { Button, Card, Empty, ErrorBox, PageHeader, Spinner } from "../ui";
import { ReviewRow } from "./dashboard";

const PAGE = 20;

export function Reviews() {
  const [offset, setOffset] = useState(0);
  const reviews = useApi(() => api.reviews({ limit: PAGE, offset }), [offset], {
    ms: 4000,
    while: (p) => p.items.some((r) => r.status === "queued" || r.status === "running"),
  });

  return (
    <div>
      <PageHeader title="Review history" subtitle="Every review run, newest first." />
      {reviews.status === "loading" && !reviews.data ? (
        <Spinner />
      ) : reviews.status === "error" && !reviews.data ? (
        <ErrorBox message={reviews.error} />
      ) : !reviews.data?.items.length ? (
        <Empty>No reviews yet.</Empty>
      ) : (
        <Card>
          {reviews.data.items.map((r) => (
            <ReviewRow key={r.id} run={r} />
          ))}
          <div className="mt-4 flex items-center justify-between text-sm text-zinc-600">
            <span>
              {offset + 1}–{offset + reviews.data.items.length} of {reviews.data.total}
            </span>
            <div className="flex gap-2">
              <Button
                variant="secondary"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE))}
              >
                Newer
              </Button>
              <Button
                variant="secondary"
                disabled={offset + PAGE >= reviews.data.total}
                onClick={() => setOffset(offset + PAGE)}
              >
                Older
              </Button>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}
