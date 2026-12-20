// Typed wrapper around the DevGuard backend API. Every page talks to the backend through here.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const V1 = `${API_URL}/api/v1`;

// ------------------------------------------------------------------ types
export type CheckResult = { status: "ok" | "error"; pgvector?: string; detail?: string };
export type ReadinessResponse = {
  status: "ok" | "degraded";
  checks: { postgres: CheckResult; redis: CheckResult };
};

export type Severity = "critical" | "high" | "medium" | "low" | "info";
export type ReviewStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export type FindingStatus = "open" | "approved" | "dismissed" | "published";

export type User = {
  id: string;
  email: string;
  name: string | null;
  github_login: string | null;
  avatar_url: string | null;
  created_at: string;
};

export type Repository = {
  id: string;
  full_name: string;
  default_branch: string;
  private: boolean;
  is_active: boolean;
  auto_review: boolean;
  github_repo_id: number | null;
  created_at: string;
};

export type PullRequest = {
  id: string;
  repository_id: string;
  number: number;
  title: string;
  author_login: string | null;
  state: string;
  head_sha: string | null;
  head_ref: string | null;
  base_ref: string | null;
  html_url: string | null;
  updated_at: string;
};

export type ReviewSummary = {
  severity_counts?: Record<Severity, number>;
  findings_total?: number;
  candidates_total?: number;
  dropped_by_verification?: { title?: string; reason?: string }[];
  tests_suggested?: number;
  simulated?: boolean;
  agents?: Record<string, string>;
  tokens?: { input: number; output: number };
  scanner_runs?: { tool: string; status: string; duration_ms: number; findings: number }[];
  scanner_hits?: number;
  files_reviewed?: string[];
  skipped_files?: { path: string; reason: string }[];
};

export type ReviewRun = {
  id: string;
  pull_request_id: string;
  head_sha: string | null;
  status: ReviewStatus;
  trigger: string;
  current_step: string | null;
  started_at: string | null;
  completed_at: string | null;
  error: string | null;
  summary: ReviewSummary;
  created_at: string;
  repository_full_name: string | null;
  pr_number: number | null;
  pr_title: string | null;
  pr_url: string | null;
};

export type Reference = { source?: string; title?: string; url?: string | null };

export type Finding = {
  id: string;
  agent: string;
  category: string;
  severity: Severity;
  title: string;
  description: string;
  file_path: string;
  start_line: number;
  end_line: number;
  code_snippet: string | null;
  suggested_fix: string | null;
  cwe_id: string | null;
  scanner_rule_id: string | null;
  evidence: Record<string, unknown>;
  references: Reference[];
  confidence: number;
  status: FindingStatus;
};

export type AgentExecution = {
  agent_name: string;
  status: string;
  model: string | null;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
  attempts: number;
  error: string | null;
};

export type TestSuggestion = {
  id: string;
  file_path: string;
  target_function: string | null;
  description: string;
  test_code: string;
  framework: string;
};

export type ReviewDetail = ReviewRun & {
  report_markdown: string | null;
  agent_executions: AgentExecution[];
  findings: Finding[];
  test_suggestions: TestSuggestion[];
};

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export type GitHubStatus = {
  app_configured: boolean;
  oauth_configured: boolean;
  webhook_secret_configured: boolean;
  public_token_configured: boolean;
  install_url: string | null;
};

export type Guidance = {
  source: string;
  title: string;
  content: string;
  url: string | null;
  score: number;
  cwe: string[];
};

export type AuditLog = {
  id: string;
  actor_label: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
};

// ------------------------------------------------------------------ token storage
// The access token lives in localStorage so it survives reloads. The dashboard never renders
// untrusted HTML (no dangerouslySetInnerHTML), which keeps XSS, the main risk of this choice, out.
const TOKEN_KEY = "devguard.token";
const listeners = new Set<() => void>();

export const tokenStore = {
  get: (): string | null =>
    typeof window === "undefined" ? null : window.localStorage.getItem(TOKEN_KEY),
  set(token: string | null) {
    if (token) window.localStorage.setItem(TOKEN_KEY, token);
    else window.localStorage.removeItem(TOKEN_KEY);
    listeners.forEach((l) => l());
  },
  subscribe(listener: () => void) {
    listeners.add(listener);
    const onStorage = (e: StorageEvent) => e.key === TOKEN_KEY && listener();
    window.addEventListener("storage", onStorage);
    return () => {
      listeners.delete(listener);
      window.removeEventListener("storage", onStorage);
    };
  },
};

// ------------------------------------------------------------------ requests
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(url: string, init?: RequestInit & { auth?: boolean }): Promise<T> {
  const token = init?.auth === false ? null : tokenStore.get();
  const res = await fetch(url, {
    ...init,
    // Only send Content-Type when there is a body: on a GET it forces an extra CORS preflight.
    headers: {
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
    cache: "no-store",
  });
  const body = await res.json().catch(() => null);
  if (res.status === 401 && token) tokenStore.set(null); // expired: back to the login page
  // /health/ready returns 503 with a useful body when degraded, so pass that through.
  if (!res.ok && !(res.status === 503 && body)) {
    const detail = body?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: { msg?: string }) => d.msg).join("; ")
          : `Request failed with ${res.status}`;
    throw new ApiError(res.status, message);
  }
  return body as T;
}

const json = (method: string, data: unknown) => ({ method, body: JSON.stringify(data) });

export const api = {
  readiness: () => request<ReadinessResponse>(`${API_URL}/health/ready`, { auth: false }),

  login: (email: string, password: string) =>
    request<{ access_token: string }>(`${V1}/auth/login`, {
      ...json("POST", { email, password }),
      auth: false,
    }),
  register: (email: string, password: string, name?: string) =>
    request<{ access_token: string }>(`${V1}/auth/register`, {
      ...json("POST", { email, password, name: name || null }),
      auth: false,
    }),
  me: () => request<User>(`${V1}/auth/me`),
  githubLoginUrl: `${V1}/auth/github/login`,
  githubStatus: () => request<GitHubStatus>(`${V1}/github/status`),

  repositories: () => request<Repository[]>(`${V1}/repositories`),
  repository: (id: string) => request<Repository>(`${V1}/repositories/${id}`),
  addRepository: (full_name: string) =>
    request<Repository>(`${V1}/repositories`, json("POST", { full_name })),
  updateRepository: (id: string, data: Partial<Pick<Repository, "auto_review" | "is_active">>) =>
    request<Repository>(`${V1}/repositories/${id}`, json("PATCH", data)),
  pulls: (repoId: string) => request<PullRequest[]>(`${V1}/repositories/${repoId}/pulls`),
  startReview: (repoId: string, number: number) =>
    request<ReviewRun>(`${V1}/repositories/${repoId}/pulls/${number}/reviews`, { method: "POST" }),

  reviews: (params: { limit?: number; offset?: number; pull_request_id?: string } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => v !== undefined && q.set(k, String(v)));
    return request<Page<ReviewRun>>(`${V1}/reviews?${q}`);
  },
  review: (id: string) => request<ReviewDetail>(`${V1}/reviews/${id}`),
  setFindingStatus: (id: string, status: Exclude<FindingStatus, "published">) =>
    request<Finding>(`${V1}/findings/${id}`, json("PATCH", { status })),
  publish: (runId: string, finding_ids: string[]) =>
    request<{ published: number; inline: number; url: string | null }>(
      `${V1}/reviews/${runId}/publish`,
      json("POST", { finding_ids }),
    ),

  guidelines: () =>
    request<{ id: string; source: string; title: string; url: string | null; chunks: number }[]>(
      `${V1}/guidelines`,
    ),
  searchGuidelines: (q: string, agent?: string) =>
    request<{ embedder: string; results: Guidance[] }>(
      `${V1}/guidelines/search?${new URLSearchParams({ q, ...(agent ? { agent } : {}) })}`,
    ),
  auditLogs: (limit = 50) => request<AuditLog[]>(`${V1}/audit-logs?limit=${limit}`),
};
