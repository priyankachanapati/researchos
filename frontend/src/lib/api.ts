/**
 * Typed client for the ResearchOS FastAPI backend (see docs/API_DOCUMENTATION.md).
 * The Clerk session token is attached as a Bearer token; the backend verifies it
 * against Clerk's JWKS and enforces ownership + Postgres RLS.
 */

export const PROJECT_STATUSES = ["draft", "active", "paused", "completed", "archived"] as const;
export type ProjectStatus = (typeof PROJECT_STATUSES)[number];

/** Statuses a researcher may set by hand; `active`/`completed` belong to the workflow engine. */
export const USER_SETTABLE_STATUSES = ["draft", "paused", "archived"] as const satisfies readonly ProjectStatus[];

export const RESEARCH_STAGES = [
  "planning",
  "literature",
  "synthesis",
  "gaps",
  "experiment_design",
  "coding",
  "results",
  "report",
] as const;
export type ResearchStage = (typeof RESEARCH_STAGES)[number];

export type ProjectDomain = "ai_ml" | "general";

export interface Me {
  id: string;
  email: string | null;
  display_name: string | null;
  role: "researcher" | "admin";
  created_at: string;
}

export interface ResearchQuestion {
  id: string;
  version: number;
  text: string;
  created_at: string;
}

export interface Project {
  id: string;
  title: string;
  description: string | null;
  domain: ProjectDomain;
  status: ProjectStatus;
  current_stage: ResearchStage | null;
  created_at: string;
  updated_at: string;
  research_question: ResearchQuestion | null;
}

export interface ProjectList {
  items: Project[];
  total: number;
  limit: number;
  offset: number;
}

export interface ProjectCreateInput {
  title: string;
  description?: string;
  domain: ProjectDomain;
  research_question?: string;
}

export interface ProjectUpdateInput {
  title?: string;
  description?: string | null;
  status?: (typeof USER_SETTABLE_STATUSES)[number];
}

export interface AuditEntry {
  id: number;
  occurred_at: string;
  actor_type: "user" | "agent" | "system";
  actor_id: string;
  action: "insert" | "update" | "delete";
  entity_type: string;
  entity_id: string | null;
  diff: Record<string, unknown>;
}

export interface ActivityEntry extends AuditEntry {
  project_id: string | null;
  project_title: string | null;
}

export interface DashboardSummary {
  total_projects: number;
  by_status: Record<ProjectStatus, number>;
  research_question_versions: number;
  last_activity_at: string | null;
}

export interface ProjectListParams {
  statuses?: ProjectStatus[];
  q?: string;
  limit?: number;
  offset?: number;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export type TokenGetter = () => Promise<string | null>;

export function apiBaseUrl(): string {
  const url = process.env.NEXT_PUBLIC_API_URL;
  if (!url) throw new Error("NEXT_PUBLIC_API_URL is not configured");
  return url.replace(/\/+$/, "");
}

function detailMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: unknown };
      if (typeof first?.msg === "string") return first.msg;
    }
  }
  return fallback;
}

export async function apiFetch<T>(
  path: string,
  getToken: TokenGetter,
  init: RequestInit = {},
  fetchImpl: typeof fetch = fetch,
): Promise<T> {
  const token = await getToken();
  if (!token) throw new ApiError(401, "You are signed out. Please sign in again.");

  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetchImpl(`${apiBaseUrl()}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Cannot reach the ResearchOS API. Is the backend running?");
  }

  if (response.status === 204) return undefined as T;

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(response.status, detailMessage(body, `Request failed (${response.status})`));
  }
  return body as T;
}

export function projectListQuery({ statuses = [], q, limit, offset }: ProjectListParams): string {
  const params = new URLSearchParams();
  for (const s of statuses) params.append("status", s);
  if (q?.trim()) params.set("q", q.trim());
  if (limit !== undefined) params.set("limit", String(limit));
  if (offset !== undefined) params.set("offset", String(offset));
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });

export const api = {
  me: (t: TokenGetter) => apiFetch<Me>("/v1/me", t),
  summary: (t: TokenGetter) => apiFetch<DashboardSummary>("/v1/dashboard/summary", t),
  activity: (t: TokenGetter, limit = 20) => apiFetch<ActivityEntry[]>(`/v1/activity?limit=${limit}`, t),

  listProjects: (t: TokenGetter, params: ProjectListParams = {}) =>
    apiFetch<ProjectList>(`/v1/projects${projectListQuery(params)}`, t),
  getProject: (t: TokenGetter, id: string) => apiFetch<Project>(`/v1/projects/${encodeURIComponent(id)}`, t),
  createProject: (t: TokenGetter, input: ProjectCreateInput) =>
    apiFetch<Project>("/v1/projects", t, { method: "POST", ...json(input) }),
  updateProject: (t: TokenGetter, id: string, input: ProjectUpdateInput) =>
    apiFetch<Project>(`/v1/projects/${encodeURIComponent(id)}`, t, { method: "PATCH", ...json(input) }),
  deleteProject: (t: TokenGetter, id: string) =>
    apiFetch<void>(`/v1/projects/${encodeURIComponent(id)}`, t, { method: "DELETE" }),

  listQuestions: (t: TokenGetter, id: string) =>
    apiFetch<ResearchQuestion[]>(`/v1/projects/${encodeURIComponent(id)}/questions`, t),
  reviseQuestion: (t: TokenGetter, id: string, text: string) =>
    apiFetch<ResearchQuestion>(`/v1/projects/${encodeURIComponent(id)}/questions`, t, {
      method: "POST",
      ...json({ text }),
    }),
  projectAudit: (t: TokenGetter, id: string, limit = 50) =>
    apiFetch<AuditEntry[]>(`/v1/projects/${encodeURIComponent(id)}/audit?limit=${limit}`, t),
};

// ----------------------------------------------------------------------------- knowledge base

export interface KBSource {
  slug: string;
  name: string;
  framework: string;
  repo_url: string;
  ref: string;
  commit_sha: string | null;
  version_label: string;
  license: string;
  homepage_url: string;
  document_count: number;
  chunk_count: number;
  last_ingested_at: string | null;
}

export interface KBStatus {
  sources: KBSource[];
  total_chunks: number;
  generation_enabled: boolean;
  answer_model: string | null;
  thresholds: { refuse_below: number; support: number; high: number; medium: number; calibrated: boolean; calibration_note: string };
}

export interface KBPassage {
  rank: number;
  chunk_id: number;
  content: string;
  heading_path: string;
  has_code: boolean;
  document_title: string;
  url: string;
  path: string;
  source_slug: string;
  source_name: string;
  framework: string;
  version: string;
  license: string;
  semantic_rank: number | null;
  keyword_rank: number | null;
  semantic_similarity: number | null;
  keyword_score: number | null;
  rrf_score: number;
  rerank_logit: number;
  relevance: number;
}

export interface KBConfidence {
  method: string;
  kind: "retrieval" | "answer";
  score: number;
  label: "high" | "medium" | "low";
  components: {
    top_relevance: number;
    supporting_passages: number;
    support_term: number;
    citation_coverage: number | null;
    verified_citation_ratio: number | null;
  };
  weights: Record<string, number>;
  thresholds: KBStatus["thresholds"];
  below_refusal_threshold: boolean;
}

export interface KBCitation {
  passage_rank: number;
  cited_text: string;
  start_char: number | null;
  end_char: number | null;
  verified: boolean;
}

export interface KBAnswer {
  id: string;
  query: string;
  source_filter: string[] | null;
  status: "answered" | "refused" | "retrieval_only" | "error";
  refusal_reason: string | null;
  answer: { segments: { text: string; citations: KBCitation[] }[] } | null;
  confidence: KBConfidence;
  passages: KBPassage[];
  model: string | null;
  usage: Record<string, unknown> | null;
  latency_ms: number | null;
  created_at: string;
}

export interface KBHistoryItem {
  id: string;
  query: string;
  status: KBAnswer["status"];
  confidence_score: number | null;
  confidence_label: KBConfidence["label"] | null;
  created_at: string;
}

export const kbApi = {
  status: (t: TokenGetter) => apiFetch<KBStatus>("/v1/kb/status", t),
  ask: (t: TokenGetter, query: string, sources?: string[]) =>
    apiFetch<KBAnswer>("/v1/kb/ask", t, {
      method: "POST",
      body: JSON.stringify({ query, sources: sources?.length ? sources : null }),
    }),
  history: (t: TokenGetter, limit = 30) => apiFetch<KBHistoryItem[]>(`/v1/kb/history?limit=${limit}`, t),
  historyItem: (t: TokenGetter, id: string) =>
    apiFetch<KBAnswer>(`/v1/kb/history/${encodeURIComponent(id)}`, t),
};
