"use client";

import { useApi } from "@/lib/hooks";
import { api, tokenStore } from "@/services/api";
import { Button, Card, ErrorBox, PageHeader, Spinner, timeAgo } from "../ui";

function Check({ ok, label }: { ok: boolean; label: string }) {
  return (
    <div className="flex items-center justify-between border-t border-zinc-100 py-2 text-sm first:border-0">
      <span className="text-zinc-700">{label}</span>
      <span className={ok ? "text-emerald-700" : "text-zinc-400"}>{ok ? "configured" : "not set"}</span>
    </div>
  );
}

export function Settings() {
  const me = useApi(() => api.me());
  const github = useApi(() => api.githubStatus());
  const audit = useApi(() => api.auditLogs(30));

  return (
    <div>
      <PageHeader title="Settings" />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 font-semibold text-zinc-900">Account</h2>
          {me.status === "loading" ? (
            <Spinner />
          ) : me.status === "error" ? (
            <ErrorBox message={me.error} />
          ) : (
            <dl className="space-y-1 text-sm">
              <div className="flex justify-between">
                <dt className="text-zinc-500">Email</dt>
                <dd>{me.data.email}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-zinc-500">GitHub</dt>
                <dd>{me.data.github_login ?? "not linked"}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-zinc-500">Member since</dt>
                <dd>{new Date(me.data.created_at).toLocaleDateString()}</dd>
              </div>
            </dl>
          )}
          <Button variant="danger" className="mt-5" onClick={() => tokenStore.set(null)}>
            Sign out
          </Button>
        </Card>

        <Card>
          <h2 className="mb-3 font-semibold text-zinc-900">GitHub integration</h2>
          {github.data ? (
            <>
              <Check ok={github.data.app_configured} label="GitHub App (webhooks, comments)" />
              <Check ok={github.data.oauth_configured} label="Sign in with GitHub" />
              <Check ok={github.data.webhook_secret_configured} label="Webhook secret" />
              <Check ok={github.data.public_token_configured} label="Token for public repositories" />
              {github.data.install_url ? (
                <a
                  href={github.data.install_url}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-4 inline-block text-sm underline"
                >
                  Install the GitHub App on your repositories
                </a>
              ) : (
                <p className="mt-4 text-xs text-zinc-500">
                  Set up the GitHub App with the steps in docs/phase-3-github-integration.md, then
                  restart the backend.
                </p>
              )}
            </>
          ) : (
            <Spinner />
          )}
        </Card>

        <Card className="lg:col-span-2">
          <h2 className="mb-3 font-semibold text-zinc-900">Your activity (audit log)</h2>
          {audit.status === "loading" ? (
            <Spinner />
          ) : audit.status === "error" ? (
            <ErrorBox message={audit.error} />
          ) : audit.data.length === 0 ? (
            <p className="text-sm text-zinc-500">No activity yet.</p>
          ) : (
            <table className="w-full text-sm">
              <tbody>
                {audit.data.map((a) => (
                  <tr key={a.id} className="border-t border-zinc-100 first:border-0">
                    <td className="py-1.5 font-mono text-xs">{a.action}</td>
                    <td className="text-xs text-zinc-500">{a.target_type}</td>
                    <td className="text-right text-xs text-zinc-500">{timeAgo(a.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </div>
  );
}
