"use client";

import { type FormEvent, useState } from "react";
import { useApi } from "@/lib/hooks";
import { api, type Guidance } from "@/services/api";
import { Button, Card, Empty, ErrorBox, Input, PageHeader, Spinner } from "../ui";

const AGENTS = ["", "security", "bug", "quality", "performance", "tests"];

export function Guidelines() {
  const docs = useApi(() => api.guidelines());
  const [q, setQ] = useState("");
  const [agent, setAgent] = useState("");
  const [results, setResults] = useState<{ embedder: string; results: Guidance[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function search(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResults(await api.searchGuidelines(q, agent || undefined));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Secure-coding guidelines"
        subtitle="The knowledge base the agents draw on (RAG). Findings cite these documents."
      />
      <Card className="mb-6">
        <form onSubmit={search} className="flex flex-wrap gap-3">
          <Input
            placeholder="e.g. user input passed to subprocess"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            minLength={2}
            required
            className="min-w-64 flex-1"
          />
          <select
            value={agent}
            onChange={(e) => setAgent(e.target.value)}
            className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm"
            aria-label="Agent"
          >
            {AGENTS.map((a) => (
              <option key={a} value={a}>
                {a || "any agent"}
              </option>
            ))}
          </select>
          <Button type="submit" disabled={busy}>
            Search
          </Button>
        </form>
        {error && <div className="mt-3"><ErrorBox message={error} /></div>}
        {results && (
          <div className="mt-5 space-y-3">
            <p className="text-xs text-zinc-500">
              Embedder: {results.embedder}
              {results.embedder.startsWith("hashing") &&
                " (offline keyword matching; add a Gemini key for semantic search)"}
            </p>
            {results.results.length === 0 ? (
              <Empty>Nothing relevant found.</Empty>
            ) : (
              results.results.map((g, i) => (
                <div key={i} className="rounded-lg border border-zinc-200 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium text-zinc-900">{g.title}</span>
                    <span className="text-xs text-zinc-500">
                      {g.source} · score {g.score.toFixed(2)} {g.cwe.length > 0 && `· ${g.cwe.join(", ")}`}
                    </span>
                  </div>
                  <p className="mt-2 whitespace-pre-wrap text-sm text-zinc-700">{g.content}</p>
                  {g.url && /^https:\/\//.test(g.url) && (
                    <a href={g.url} target="_blank" rel="noreferrer" className="mt-2 inline-block text-xs underline">
                      Source
                    </a>
                  )}
                </div>
              ))
            )}
          </div>
        )}
      </Card>

      <h2 className="mb-3 font-semibold text-zinc-900">Documents</h2>
      {docs.status === "loading" ? (
        <Spinner />
      ) : docs.status === "error" ? (
        <ErrorBox message={docs.error} />
      ) : docs.data.length === 0 ? (
        <Empty>
          No guidelines loaded. Run <code>python -m app.rag.ingest</code> in the backend folder.
        </Empty>
      ) : (
        <div className="grid gap-2 md:grid-cols-2">
          {docs.data.map((d) => (
            <div key={d.id} className="rounded-lg border border-zinc-200 bg-white px-4 py-3 text-sm">
              <div className="font-medium text-zinc-900">{d.title}</div>
              <div className="text-xs text-zinc-500">
                {d.source} · {d.chunks} sections
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
