"use client";

import Link from "next/link";
import { useApi } from "@/lib/hooks";
import { api, type ReviewRun, type Severity } from "@/services/api";
import { SystemStatus } from "../system-status";
import {
  Card,
  Empty,
  ErrorBox,
  PageHeader,
  SEVERITY_STYLE,
  SeverityBadge,
  Spinner,
  StatusBadge,
  TextLink,
  timeAgo,
  cx,
} from "../ui";

const SEVERITIES: Severity[] = ["critical", "high", "medium", "low", "info"];

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <Card>
      <div className="text-xs font-medium uppercase tracking-wide text-zinc-500">{label}</div>
      <div className="mt-2 text-3xl font-semibold text-zinc-900">{value}</div>
      {hint && <div className="mt-1 text-xs text-zinc-500">{hint}</div>}
    </Card>
  );
}

export function ReviewRow({ run }: { run: ReviewRun }) {
  const counts = run.summary.severity_counts;
  return (
    <Link
      href={`/reviews/${run.id}`}
      className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-zinc-100 px-1 py-3 last:border-0 hover:bg-zinc-50"
    >
      <StatusBadge status={run.status} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium text-zinc-900">
          {run.repository_full_name}#{run.pr_number}{" "}
          <span className="font-normal text-zinc-600">{run.pr_title}</span>
        </div>
        <div className="text-xs text-zinc-500">
          {run.trigger} · {timeAgo(run.created_at)}
          {run.status === "running" && run.current_step && ` · ${run.current_step}`}
          {run.summary.simulated && " · simulated"}
        </div>
      </div>
      <div className="flex gap-1">
        {counts &&
          SEVERITIES.filter((s) => counts[s]).map((s) => (
            <span key={s} className={cx("rounded px-1.5 py-0.5 text-xs font-semibold", SEVERITY_STYLE[s])}>
              {counts[s]} {s}
            </span>
          ))}
        {run.status === "completed" && !run.summary.findings_total && (
          <span className="text-xs text-emerald-700">no issues</span>
        )}
      </div>
    </Link>
  );
}

export function Dashboard() {
  const reviews = useApi(() => api.reviews({ limit: 100 }), [], {
    ms: 4000,
    while: (p) => p.items.some((r) => r.status === "queued" || r.status === "running"),
  });
  const repos = useApi(() => api.repositories());

  if (reviews.status === "loading") return <Spinner />;
  if (reviews.status === "error" && !reviews.data) return <ErrorBox message={reviews.error} />;
  const runs = reviews.data!.items;
  const totals = Object.fromEntries(SEVERITIES.map((s) => [s, 0])) as Record<Severity, number>;
  runs.forEach((r) =>
    SEVERITIES.forEach((s) => (totals[s] += r.summary.severity_counts?.[s] ?? 0)),
  );
  const done = runs.filter((r) => r.status === "completed");
  const active = runs.filter((r) => r.status === "queued" || r.status === "running");

  return (
    <div>
      <PageHeader title="Dashboard" subtitle="Recent pull request reviews across your repositories." />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Repositories" value={repos.data?.length ?? "–"} />
        <Stat label="Reviews" value={reviews.data!.total} hint={`${active.length} in progress`} />
        <Stat
          label="Critical + high"
          value={totals.critical + totals.high}
          hint={`in the last ${runs.length} reviews`}
        />
        <Stat
          label="Clean reviews"
          value={done.filter((r) => !r.summary.findings_total).length}
          hint={`of ${done.length} completed`}
        />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="font-semibold text-zinc-900">Recent reviews</h2>
            <TextLink href="/reviews">View all</TextLink>
          </div>
          {runs.length === 0 ? (
            <Empty>
              No reviews yet. <TextLink href="/repositories">Add a repository</TextLink> and run a
              review, or install the GitHub App so new pull requests are reviewed automatically.
            </Empty>
          ) : (
            runs.slice(0, 8).map((r) => <ReviewRow key={r.id} run={r} />)
          )}
        </Card>
        <div className="space-y-6">
          <Card>
            <h2 className="mb-3 font-semibold text-zinc-900">Findings by severity</h2>
            <div className="space-y-2">
              {SEVERITIES.map((s) => {
                const max = Math.max(1, ...Object.values(totals));
                return (
                  <div key={s} className="flex items-center gap-2 text-sm">
                    <span className="w-20">
                      <SeverityBadge severity={s} />
                    </span>
                    <div className="h-2 flex-1 rounded-full bg-zinc-100">
                      <div
                        className={cx("h-2 rounded-full", SEVERITY_STYLE[s])}
                        style={{ width: `${(totals[s] / max) * 100}%` }}
                      />
                    </div>
                    <span className="w-8 text-right tabular-nums text-zinc-700">{totals[s]}</span>
                  </div>
                );
              })}
            </div>
          </Card>
          <Card>
            <h2 className="mb-3 font-semibold text-zinc-900">System</h2>
            <SystemStatus />
          </Card>
        </div>
      </div>
    </div>
  );
}
