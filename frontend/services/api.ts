// Small typed wrapper around the DevGuard backend API.
// Every dashboard page will call the backend through this file (Phase 8).

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type CheckResult = { status: "ok" | "error"; pgvector?: string; detail?: string };

export type ReadinessResponse = {
  status: "ok" | "degraded";
  checks: { postgres: CheckResult; redis: CheckResult };
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    // Only send Content-Type when there is a body: on a GET it forces an extra CORS preflight.
    headers: { ...(init?.body ? { "Content-Type": "application/json" } : {}), ...init?.headers },
    cache: "no-store",
  });
  const body = await res.json().catch(() => null);
  // /health/ready returns 503 with a useful body when degraded, so pass that through.
  if (!res.ok && !(res.status === 503 && body)) {
    throw new ApiError(res.status, `Request to ${path} failed with ${res.status}`);
  }
  return body as T;
}

export const api = {
  readiness: () => request<ReadinessResponse>("/health/ready"),
};
