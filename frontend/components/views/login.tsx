"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { useToken } from "@/lib/hooks";
import { api, tokenStore } from "@/services/api";
import { Button, Card, ErrorBox, Input, Spinner } from "../ui";

export function Landing() {
  const token = useToken();
  return (
    <div>
      <div className="mb-6 grid h-10 w-10 place-items-center rounded-lg bg-zinc-900 text-sm font-semibold text-white">
        DG
      </div>
      <h1 className="text-3xl font-semibold tracking-tight text-zinc-900">DevGuard AI</h1>
      <p className="mt-3 text-zinc-600">
        Multi-agent code review and application security for GitHub pull requests. Static
        scanners and AI agents review every change; a human approves what gets posted.
      </p>
      <div className="mt-8 flex gap-3">
        <Link
          href={token ? "/dashboard" : "/login"}
          className="rounded-lg bg-zinc-900 px-4 py-2 text-sm font-medium text-white hover:bg-zinc-700"
        >
          {token ? "Open dashboard" : "Sign in"}
        </Link>
      </div>
    </div>
  );
}

const GITHUB_ERRORS: Record<string, string> = {
  github: "GitHub sign-in failed or was cancelled. Please try again.",
};

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const token = useToken();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(GITHUB_ERRORS[params.get("error") ?? ""] ?? null);
  const [oauth, setOauth] = useState(false);

  useEffect(() => {
    if (token) router.replace("/dashboard");
  }, [token, router]);
  useEffect(() => {
    api.githubStatus().then((s) => setOauth(s.oauth_configured), () => setOauth(false));
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res =
        mode === "login" ? await api.login(email, password) : await api.register(email, password);
      tokenStore.set(res.access_token); // the effect above redirects
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="w-full max-w-sm p-7">
      <h1 className="text-xl font-semibold text-zinc-900">
        {mode === "login" ? "Sign in to DevGuard" : "Create an account"}
      </h1>
      {oauth && (
        <>
          <a
            href={api.githubLoginUrl}
            className="mt-6 flex w-full items-center justify-center gap-2 rounded-lg bg-zinc-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-zinc-700"
          >
            Continue with GitHub
          </a>
          <div className="my-5 flex items-center gap-3 text-xs text-zinc-400">
            <span className="h-px flex-1 bg-zinc-200" />
            or with email
            <span className="h-px flex-1 bg-zinc-200" />
          </div>
        </>
      )}
      <form onSubmit={submit} className={oauth ? "space-y-3" : "mt-6 space-y-3"}>
        <label className="block text-sm">
          <span className="mb-1 block text-zinc-700">Email</span>
          <Input
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label className="block text-sm">
          <span className="mb-1 block text-zinc-700">Password</span>
          <Input
            type="password"
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            required
            minLength={mode === "register" ? 12 : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {mode === "register" && (
            <span className="mt-1 block text-xs text-zinc-500">At least 12 characters.</span>
          )}
        </label>
        {error && <ErrorBox message={error} />}
        <Button type="submit" disabled={busy} className="w-full">
          {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
        </Button>
      </form>
      <button
        onClick={() => {
          setMode(mode === "login" ? "register" : "login");
          setError(null);
        }}
        className="mt-4 w-full text-center text-sm text-zinc-600 hover:text-zinc-900"
      >
        {mode === "login" ? "No account? Create one" : "Have an account? Sign in"}
      </button>
    </Card>
  );
}

/** GitHub OAuth lands here with the DevGuard token in the URL fragment (never sent to a server). */
export function GitHubCallback() {
  const router = useRouter();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
    // Remove the token from the address bar and browser history straight away.
    window.history.replaceState(null, "", window.location.pathname);
    if (token) {
      tokenStore.set(token);
      router.replace("/dashboard");
    } else {
      setFailed(true);
    }
  }, [router]);

  return failed ? (
    <ErrorBox message="Sign-in did not complete. Go back to the sign-in page and try again." />
  ) : (
    <Spinner label="Signing you in" />
  );
}
