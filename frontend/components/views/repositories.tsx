"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";
import { useApi } from "@/lib/hooks";
import { api } from "@/services/api";
import { Button, Card, Empty, ErrorBox, Input, PageHeader, Spinner, timeAgo } from "../ui";

export function Repositories() {
  const repos = useApi(() => api.repositories());
  const github = useApi(() => api.githubStatus());
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.addRepository(name.trim());
      setName("");
      await repos.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Repositories"
        subtitle="Repositories from your GitHub App installation appear here automatically. You can also add a public repository to review its pull requests on demand."
        actions={
          github.data?.install_url && (
            <a
              href={github.data.install_url}
              target="_blank"
              rel="noreferrer"
              className="rounded-lg border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium text-zinc-800 hover:bg-zinc-100"
            >
              Install GitHub App
            </a>
          )
        }
      />
      <Card className="mb-6">
        <form onSubmit={add} className="flex flex-wrap gap-3">
          <Input
            placeholder="owner/name, e.g. pallets/markupsafe"
            value={name}
            onChange={(e) => setName(e.target.value)}
            pattern="[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+"
            required
            className="max-w-md flex-1"
          />
          <Button type="submit" disabled={busy}>
            Add repository
          </Button>
        </form>
        {error && <div className="mt-3"><ErrorBox message={error} /></div>}
      </Card>

      {repos.status === "loading" ? (
        <Spinner />
      ) : repos.status === "error" ? (
        <ErrorBox message={repos.error} />
      ) : repos.data.length === 0 ? (
        <Empty>No repositories yet.</Empty>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {repos.data.map((r) => (
            <Link key={r.id} href={`/repositories/${r.id}`}>
              <Card className="transition-colors hover:border-zinc-400">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-zinc-900">{r.full_name}</span>
                  <span className="text-xs text-zinc-500">{r.private ? "private" : "public"}</span>
                </div>
                <div className="mt-2 flex gap-3 text-xs text-zinc-500">
                  <span>{r.github_repo_id ? "GitHub App" : "added manually"}</span>
                  <span>auto-review {r.auto_review ? "on" : "off"}</span>
                  {!r.is_active && <span className="text-red-600">inactive</span>}
                  <span>added {timeAgo(r.created_at)}</span>
                </div>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
