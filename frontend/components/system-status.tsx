"use client";

import { useEffect, useState } from "react";
import { api, API_URL, type ReadinessResponse } from "@/services/api";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; data: ReadinessResponse };

function Badge({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
        ok ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-800"
      }`}
    >
      {label}
    </span>
  );
}

export function SystemStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    api
      .readiness()
      .then((data) => setState({ kind: "ready", data }))
      .catch((err: Error) => setState({ kind: "error", message: err.message }));
  }, []);

  if (state.kind === "loading") {
    return <p className="text-sm text-zinc-500">Checking backend at {API_URL}…</p>;
  }
  if (state.kind === "error") {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800">
        Backend unreachable at {API_URL}. Is <code>uvicorn</code> running? ({state.message})
      </div>
    );
  }

  const { checks } = state.data;
  const rows = [
    { name: "API", ok: true, info: "FastAPI" },
    { name: "PostgreSQL", ok: checks.postgres.status === "ok", info: checks.postgres.detail ?? "" },
    {
      name: "pgvector",
      ok: !!checks.postgres.pgvector && checks.postgres.pgvector !== "missing",
      info: checks.postgres.pgvector ?? "unknown",
    },
    { name: "Redis", ok: checks.redis.status === "ok", info: checks.redis.detail ?? "" },
  ];

  return (
    <ul className="divide-y divide-zinc-200 rounded-lg border border-zinc-200 bg-white">
      {rows.map((r) => (
        <li key={r.name} className="flex items-center justify-between px-4 py-3 text-sm">
          <span className="font-medium text-zinc-800">{r.name}</span>
          <span className="flex items-center gap-3 text-zinc-500">
            {r.info}
            <Badge ok={r.ok} label={r.ok ? "healthy" : "down"} />
          </span>
        </li>
      ))}
    </ul>
  );
}
