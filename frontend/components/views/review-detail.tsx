"use client";

import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { useApi } from "@/lib/hooks";
import {
  api,
  type Finding,
  type FindingStatus,
  type ReviewDetail,
  type Severity,
} from "@/services/api";
import {
  Button,
  Card,
  cx,
  duration,
  Empty,
  ErrorBox,
  PageHeader,
  SeverityBadge,
  Spinner,
  StatusBadge,
  timeAgo,
} from "../ui";

const STEPS: { key: string; label: string; also?: string[] }[] = [
  { key: "receive_pr", label: "Receive" },
  { key: "fetch_context", label: "Fetch PR" },
  { key: "parse_code", label: "Parse" },
  { key: "run_scanners", label: "Scanners" },
  { key: "retrieve_guidance", label: "Agents", also: ["aggregate"] },
  { key: "verify", label: "Verify" },
  { key: "generate_report", label: "Report", also: ["store_results"] },
];

function Progress({ run }: { run: ReviewDetail }) {
  const finished = run.status === "completed";
  const current = run.current_step ?? "";
  const index = STEPS.findIndex((s) => s.key === current || s.also?.includes(current));
  return (
    <ol className="flex flex-wrap items-center gap-1 text-xs">
      {STEPS.map((s, i) => {
        const done = finished || (index >= 0 && i < index);
        const active = !finished && i === index;
        const failed = run.status === "failed" && active;
        return (
          <li key={s.key} className="flex items-center gap-1">
            <span
              className={cx(
                "rounded-full px-2.5 py-1 font-medium",
                failed
                  ? "bg-red-100 text-red-800"
                  : done
                    ? "bg-emerald-100 text-emerald-800"
                    : active
                      ? "animate-pulse bg-blue-100 text-blue-800"
                      : "bg-zinc-100 text-zinc-500",
              )}
            >
              {done ? "✓ " : ""}
              {s.label}
            </span>
            {i < STEPS.length - 1 && <span className="text-zinc-300">→</span>}
          </li>
        );
      })}
    </ol>
  );
}

const SEV_ORDER: Severity[] = ["critical", "high", "medium", "low", "info"];

function FindingCard({
  finding,
  selected,
  onSelect,
  onStatus,
  busy,
}: {
  finding: Finding;
  selected: boolean;
  onSelect: (v: boolean) => void;
  onStatus: (s: Exclude<FindingStatus, "published">) => void;
  busy: boolean;
}) {
  const [open, setOpen] = useState(finding.severity === "critical" || finding.severity === "high");
  const f = finding;
  return (
    <div className={cx("rounded-lg border bg-white", selected ? "border-zinc-900" : "border-zinc-200")}>
      <div className="flex items-start gap-3 p-4">
        <input
          type="checkbox"
          aria-label="Select for publishing"
          className="mt-1"
          checked={selected}
          disabled={f.status !== "approved"}
          title={f.status !== "approved" ? "Approve a finding before publishing it" : undefined}
          onChange={(e) => onSelect(e.target.checked)}
        />
        <div className="min-w-0 flex-1">
          <button onClick={() => setOpen(!open)} className="flex w-full flex-wrap items-center gap-2 text-left">
            <SeverityBadge severity={f.severity} />
            <span className="font-medium text-zinc-900">{f.title}</span>
            {f.cwe_id && <span className="text-xs text-zinc-500">{f.cwe_id}</span>}
          </button>
          <div className="mt-1 flex flex-wrap gap-x-3 text-xs text-zinc-500">
            <span className="font-mono">
              {f.file_path}:{f.start_line}
              {f.end_line !== f.start_line && `-${f.end_line}`}
            </span>
            <span>{f.agent} agent</span>
            <span>confidence {(f.confidence * 100).toFixed(0)}%</span>
            {f.scanner_rule_id && <span>scanner: {f.scanner_rule_id}</span>}
          </div>
          {open && (
            <div className="mt-3 space-y-3 text-sm text-zinc-700">
              <p className="whitespace-pre-wrap">{f.description}</p>
              {f.code_snippet && (
                <pre className="overflow-x-auto rounded-md bg-zinc-950 p-3 font-mono text-xs text-zinc-100">
                  {f.code_snippet}
                </pre>
              )}
              {f.suggested_fix && (
                <div>
                  <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-zinc-500">
                    Suggested fix
                  </div>
                  <pre className="overflow-x-auto whitespace-pre-wrap rounded-md bg-emerald-50 p-3 font-mono text-xs text-emerald-950">
                    {f.suggested_fix}
                  </pre>
                </div>
              )}
              {f.references.length > 0 && (
                <div className="text-xs">
                  <span className="font-semibold text-zinc-500">References: </span>
                  {f.references.map((r, i) => (
                    <span key={i}>
                      {i > 0 && " · "}
                      {r.url && /^https:\/\//.test(r.url) ? (
                        <a href={r.url} target="_blank" rel="noreferrer" className="underline">
                          {r.title}
                        </a>
                      ) : (
                        r.title
                      )}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
        <div className="flex shrink-0 flex-col items-end gap-2">
          <StatusBadge status={f.status} />
          {f.status !== "published" && (
            <div className="flex gap-1">
              {f.status !== "approved" && (
                <Button variant="secondary" disabled={busy} onClick={() => onStatus("approved")}>
                  Approve
                </Button>
              )}
              {f.status !== "dismissed" && (
                <Button variant="secondary" disabled={busy} onClick={() => onStatus("dismissed")}>
                  Dismiss
                </Button>
              )}
              {f.status !== "open" && (
                <Button variant="secondary" disabled={busy} onClick={() => onStatus("open")}>
                  Reset
                </Button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

type Tab = "findings" | "tests" | "agents" | "report";

export function ReviewDetailView() {
  const { id } = useParams<{ id: string }>();
  const review = useApi(() => api.review(id), [id], {
    ms: 2000,
    while: (r) => r.status === "queued" || r.status === "running",
  });
  const [tab, setTab] = useState<Tab>("findings");
  const [filter, setFilter] = useState<Severity | "all">("all");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const findings = useMemo(
    () =>
      [...(review.data?.findings ?? [])]
        .filter((f) => filter === "all" || f.severity === filter)
        .sort((a, b) => SEV_ORDER.indexOf(a.severity) - SEV_ORDER.indexOf(b.severity)),
    [review.data, filter],
  );

  if (review.status === "loading" && !review.data) return <Spinner />;
  if (!review.data) return <ErrorBox message={review.error ?? "Not found"} />;
  const run = review.data;
  const s = run.summary;
  const live = run.status === "queued" || run.status === "running";

  async function setStatus(f: Finding, status: Exclude<FindingStatus, "published">) {
    setBusy(true);
    try {
      await api.setFindingStatus(f.id, status);
      if (status !== "approved") selected.delete(f.id);
      setSelected(new Set(selected));
      await review.reload();
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function publish() {
    setBusy(true);
    setNotice(null);
    try {
      const res = await api.publish(run.id, [...selected]);
      setNotice({
        ok: true,
        text: `Posted ${res.published} finding(s) to GitHub (${res.inline} inline).`,
      });
      setSelected(new Set());
      await review.reload();
    } catch (err) {
      setNotice({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  const approved = run.findings.filter((f) => f.status === "approved");

  return (
    <div>
      <PageHeader
        title={
          <span>
            {run.repository_full_name}#{run.pr_number}{" "}
            <span className="font-normal text-zinc-500">{run.pr_title}</span>
          </span>
        }
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={run.status} />
            <span>
              {run.trigger} review · started {timeAgo(run.started_at ?? run.created_at)}
              {run.completed_at && ` · took ${duration(run.started_at, run.completed_at)}`}
              {run.head_sha && ` · ${run.head_sha.slice(0, 7)}`}
            </span>
            {run.pr_url && /^https:\/\//.test(run.pr_url) && (
              <a href={run.pr_url} target="_blank" rel="noreferrer" className="underline">
                open on GitHub
              </a>
            )}
          </span>
        }
      />

      <Card className="mb-4">
        <Progress run={run} />
        {live && (
          <p className="mt-3 text-xs text-zinc-500">
            Updating live · current step: {run.current_step ?? "waiting for a worker"}
          </p>
        )}
        {run.error && (
          <div className="mt-3">
            <ErrorBox message={run.error} />
          </div>
        )}
      </Card>

      {s.simulated && (
        <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <strong>Simulated mode.</strong> No Gemini API key was configured for this review, so
          findings come from the scanners and deterministic heuristics, not from AI reasoning.
        </div>
      )}

      {run.status === "completed" && (
        <div className="mb-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
          {[
            ["Files", s.files_reviewed?.length ?? 0],
            ["Findings", s.findings_total ?? 0],
            ["Dropped by verifier", s.dropped_by_verification?.length ?? 0],
            ["Scanner hits", s.scanner_hits ?? 0],
            ["Tokens", ((s.tokens?.input ?? 0) + (s.tokens?.output ?? 0)).toLocaleString()],
          ].map(([label, value]) => (
            <Card key={label as string} className="p-3">
              <div className="text-xs text-zinc-500">{label}</div>
              <div className="text-xl font-semibold text-zinc-900">{value}</div>
            </Card>
          ))}
        </div>
      )}

      <div className="mb-4 flex gap-1 border-b border-zinc-200">
        {(
          [
            ["findings", `Findings (${run.findings.length})`],
            ["tests", `Tests (${run.test_suggestions.length})`],
            ["agents", "Agents & scanners"],
            ["report", "Report"],
          ] as [Tab, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={cx(
              "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
              tab === key
                ? "border-zinc-900 text-zinc-900"
                : "border-transparent text-zinc-500 hover:text-zinc-800",
            )}
          >
            {label}
          </button>
        ))}
      </div>

      {notice && (
        <div
          className={cx(
            "mb-4 rounded-lg px-4 py-3 text-sm",
            notice.ok ? "bg-emerald-50 text-emerald-900" : "bg-red-50 text-red-800",
          )}
        >
          {notice.text}
        </div>
      )}

      {tab === "findings" && (
        <div>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <div className="flex gap-1 text-sm">
              {(["all", ...SEV_ORDER] as const).map((sev) => (
                <button
                  key={sev}
                  onClick={() => setFilter(sev)}
                  className={cx(
                    "rounded-md px-2.5 py-1",
                    filter === sev ? "bg-zinc-900 text-white" : "text-zinc-600 hover:bg-zinc-100",
                  )}
                >
                  {sev}
                  {sev !== "all" && ` ${s.severity_counts?.[sev] ?? 0}`}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs text-zinc-500">
                {approved.length} approved · {selected.size} selected
              </span>
              <Button
                variant="secondary"
                disabled={!approved.length}
                onClick={() => setSelected(new Set(approved.map((f) => f.id)))}
              >
                Select approved
              </Button>
              <Button disabled={busy || selected.size === 0} onClick={publish}>
                Publish to GitHub
              </Button>
            </div>
          </div>
          <p className="mb-3 text-xs text-zinc-500">
            Nothing is posted automatically. Approve the findings you agree with, select them and
            publish: DevGuard adds one comment-only review to the PR.
          </p>
          {live ? (
            <Spinner label="Review in progress" />
          ) : findings.length === 0 ? (
            <Empty>
              {run.status === "completed" ? "No issues found in the changed code." : "No findings."}
            </Empty>
          ) : (
            <div className="space-y-2">
              {findings.map((f) => (
                <FindingCard
                  key={f.id}
                  finding={f}
                  busy={busy}
                  selected={selected.has(f.id)}
                  onSelect={(v) => {
                    const next = new Set(selected);
                    if (v) next.add(f.id);
                    else next.delete(f.id);
                    setSelected(next);
                  }}
                  onStatus={(st) => setStatus(f, st)}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {tab === "tests" &&
        (run.test_suggestions.length === 0 ? (
          <Empty>No test suggestions.</Empty>
        ) : (
          <div className="space-y-3">
            <p className="text-xs text-zinc-500">
              Suggested tests are never run by DevGuard. Review them before adding them to your
              project.
            </p>
            {run.test_suggestions.map((t) => (
              <Card key={t.id}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-medium text-zinc-900">
                    {t.target_function ?? t.file_path}{" "}
                    <span className="font-normal text-zinc-500">
                      · {t.file_path} · {t.framework}
                    </span>
                  </div>
                  <Button variant="secondary" onClick={() => navigator.clipboard.writeText(t.test_code)}>
                    Copy
                  </Button>
                </div>
                <p className="mt-1 text-sm text-zinc-600">{t.description}</p>
                <pre className="mt-3 overflow-x-auto rounded-md bg-zinc-950 p-3 font-mono text-xs text-zinc-100">
                  {t.test_code}
                </pre>
              </Card>
            ))}
          </div>
        ))}

      {tab === "agents" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <h3 className="mb-2 font-semibold text-zinc-900">Agents</h3>
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-zinc-500">
                <tr>
                  <th className="py-1">Agent</th>
                  <th>Status</th>
                  <th>Model</th>
                  <th className="text-right">Tokens</th>
                  <th className="text-right">Time</th>
                </tr>
              </thead>
              <tbody>
                {run.agent_executions.map((a) => (
                  <tr key={a.agent_name} className="border-t border-zinc-100" title={a.error ?? ""}>
                    <td className="py-1.5 font-medium">{a.agent_name}</td>
                    <td className={a.status === "failed" ? "text-red-700" : ""}>{a.status}</td>
                    <td className="text-xs text-zinc-500">{a.model}</td>
                    <td className="text-right tabular-nums">{a.input_tokens + a.output_tokens}</td>
                    <td className="text-right tabular-nums">{(a.latency_ms / 1000).toFixed(1)} s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <Card>
            <h3 className="mb-2 font-semibold text-zinc-900">Scanners</h3>
            {(s.scanner_runs ?? []).map((r) => (
              <div key={r.tool} className="flex justify-between border-t border-zinc-100 py-1.5 text-sm first:border-0">
                <span className="font-medium">{r.tool}</span>
                <span className={r.status === "ok" ? "text-zinc-600" : "text-red-700"}>
                  {r.status} · {r.findings} · {(r.duration_ms / 1000).toFixed(1)} s
                </span>
              </div>
            ))}
            {!!s.skipped_files?.length && (
              <>
                <h4 className="mt-4 mb-1 text-xs font-semibold uppercase text-zinc-500">Skipped files</h4>
                {s.skipped_files.map((f) => (
                  <div key={f.path} className="text-xs text-zinc-600">
                    <span className="font-mono">{f.path}</span>: {f.reason}
                  </div>
                ))}
              </>
            )}
            {!!s.dropped_by_verification?.length && (
              <>
                <h4 className="mt-4 mb-1 text-xs font-semibold uppercase text-zinc-500">
                  Dropped by verification
                </h4>
                {s.dropped_by_verification.slice(0, 20).map((d, i) => (
                  <div key={i} className="text-xs text-zinc-600">
                    {d.title}: {d.reason}
                  </div>
                ))}
              </>
            )}
          </Card>
        </div>
      )}

      {tab === "report" && (
        <Card>
          {/* Rendered as plain text on purpose: the report contains model-written text. */}
          <pre className="whitespace-pre-wrap font-sans text-sm text-zinc-800">
            {run.report_markdown ?? "The report is written when the review finishes."}
          </pre>
        </Card>
      )}
    </div>
  );
}
