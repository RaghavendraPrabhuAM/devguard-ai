"use client";

import { useParams, useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { useApi } from "@/lib/hooks";
import { api } from "@/services/api";
import { Button, Card, Empty, ErrorBox, Input, PageHeader, Spinner, timeAgo } from "../ui";
import { ReviewRow } from "./dashboard";

export function RepositoryDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const repo = useApi(() => api.repository(id), [id]);
  const pulls = useApi(() => api.pulls(id), [id]);
  const reviews = useApi(() => api.reviews({ limit: 100 }), [id]);
  const [number, setNumber] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start(prNumber: number) {
    setBusy(true);
    setError(null);
    try {
      const run = await api.startReview(id, prNumber);
      router.push(`/reviews/${run.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  async function toggleAuto() {
    if (!repo.data) return;
    repo.setData(await api.updateRepository(id, { auto_review: !repo.data.auto_review }));
  }

  if (repo.status === "loading") return <Spinner />;
  if (repo.status === "error") return <ErrorBox message={repo.error} />;
  const pullIds = new Set((pulls.data ?? []).map((p) => p.id));
  const runs = (reviews.data?.items ?? []).filter((r) => pullIds.has(r.pull_request_id));

  return (
    <div>
      <PageHeader
        title={repo.data.full_name}
        subtitle={`${repo.data.private ? "Private" : "Public"} · default branch ${repo.data.default_branch}`}
        actions={
          <Button variant="secondary" onClick={toggleAuto}>
            Auto-review: {repo.data.auto_review ? "on" : "off"}
          </Button>
        }
      />
      <Card className="mb-6">
        <h2 className="font-semibold text-zinc-900">Review a pull request</h2>
        <p className="mt-1 text-sm text-zinc-600">
          Runs the scanners and agents on the PR now. Nothing is posted to GitHub until you approve
          findings.
        </p>
        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            start(Number(number));
          }}
          className="mt-4 flex gap-3"
        >
          <Input
            type="number"
            min={1}
            placeholder="PR number"
            value={number}
            onChange={(e) => setNumber(e.target.value)}
            required
            className="max-w-40"
          />
          <Button type="submit" disabled={busy}>
            {busy ? "Starting…" : "Run review"}
          </Button>
        </form>
        {error && <div className="mt-3"><ErrorBox message={error} /></div>}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-2 font-semibold text-zinc-900">Pull requests</h2>
          {pulls.status === "loading" ? (
            <Spinner />
          ) : !pulls.data?.length ? (
            <Empty>No pull requests seen yet.</Empty>
          ) : (
            pulls.data.map((p) => (
              <div
                key={p.id}
                className="flex items-center gap-3 border-b border-zinc-100 py-2.5 last:border-0"
              >
                <span className="w-12 text-sm text-zinc-500">#{p.number}</span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-zinc-900">{p.title}</div>
                  <div className="text-xs text-zinc-500">
                    {p.author_login} · {p.state} · {timeAgo(p.updated_at)}
                  </div>
                </div>
                <Button variant="secondary" disabled={busy} onClick={() => start(p.number)}>
                  Review
                </Button>
              </div>
            ))
          )}
        </Card>
        <Card>
          <h2 className="mb-2 font-semibold text-zinc-900">Reviews</h2>
          {runs.length ? runs.map((r) => <ReviewRow key={r.id} run={r} />) : <Empty>None yet.</Empty>}
        </Card>
      </div>
    </div>
  );
}
