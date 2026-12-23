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
  active_runs: number;
  pending_approvals: number;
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
    if (detail && typeof detail === "object" && "message" in detail && typeof (detail as { message: unknown }).message === "string")
      return (detail as { message: string }).message;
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

/** Authenticated binary download (report exports); errors surface like apiFetch's. */
export async function apiDownload(
  path: string,
  getToken: TokenGetter,
  fetchImpl: typeof fetch = fetch,
): Promise<Blob> {
  const token = await getToken();
  if (!token) throw new ApiError(401, "You are signed out. Please sign in again.");
  let response: Response;
  try {
    response = await fetchImpl(`${apiBaseUrl()}${path}`, { headers: { Authorization: `Bearer ${token}` } });
  } catch {
    throw new ApiError(0, "Cannot reach the ResearchOS API. Is the backend running?");
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw new ApiError(response.status, detailMessage(body, `Download failed (${response.status})`));
  }
  return response.blob();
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

// ----------------------------------------------------------------------------- workflows (Phase 3)

export type RunStatus = "queued" | "running" | "waiting_approval" | "completed" | "failed" | "cancelled";
export const ACTIVE_RUN_STATUSES: RunStatus[] = ["queued", "running", "waiting_approval"];

export interface Capabilities {
  agents_enabled: boolean;
  agent_model: string | null;
  kb_answers_enabled: boolean;
  sandbox_enabled?: boolean;
}

export interface Run {
  id: string;
  project_id: string;
  status: RunStatus;
  current_stage: ResearchStage | null;
  completed_through: ResearchStage | null;
  question_version: number;
  seed: number;
  config: Record<string, unknown>;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface StageExecution {
  id: string;
  stage: ResearchStage;
  attempt: number;
  status: "running" | "succeeded" | "failed" | "waiting_approval" | "superseded";
  output_type: string | null;
  output_id: string | null;
  error: string | null;
  started_at: string;
  ended_at: string | null;
}

export interface RunDetail {
  run: Run;
  stages: StageExecution[];
  usage: {
    calls: number;
    input_tokens: number;
    output_tokens: number;
    total_latency_ms: number;
    by_model: Record<string, { calls: number; input_tokens: number; output_tokens: number; latency_ms: number }>;
  };
  pending_approval_id: string | null;
}

export interface AgentEvent {
  id: number;
  run_id: string;
  stage: ResearchStage | null;
  agent: string;
  type: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface PlanContent {
  title: string;
  research_question: string;
  summary: string;
  objectives: { id: string; statement: string; success_criteria: string[] }[];
  sub_questions: { id: string; question: string; objective_ids: string[] }[];
  stages: { stage: ResearchStage; goal: string; tasks: string[]; outputs: string[]; objective_ids: string[] }[];
  search_queries: string[];
  scope: { in_scope: string[]; out_of_scope: string[] };
  resources: { type: string; name: string; purpose: string }[];
  expected_outcomes: string[];
  risks: { risk: string; mitigation: string }[];
  assumptions: string[];
}

export interface Plan {
  id: string;
  project_id: string;
  run_id: string | null;
  version: number;
  content: PlanContent;
  status: "draft" | "pending_approval" | "approved" | "rejected" | "superseded";
  author_type: "agent" | "user" | "system";
  author_id: string;
  based_on: string | null;
  revision_feedback: string | null;
  rules_passed: boolean;
  created_at: string;
}

export interface RuleEvaluation {
  rule_id: string;
  rule_version: number;
  title: string | null;
  passed: boolean;
  severity: "error" | "warning" | "info";
  explanation: string;
  details: Record<string, unknown>;
}

export type ApprovalDecision = "approve" | "reject" | "request_revision";

export interface Approval {
  id: string;
  project_id: string;
  project_title: string | null;
  run_id: string;
  gate: "plan" | "gap" | "design" | "code" | "plan_change" | "report";
  target_type: string;
  target_id: string;
  target_version: number;
  status: "pending" | "approved" | "rejected" | "revision_requested" | "cancelled";
  summary: {
    title?: string;
    objectives?: number;
    stages?: number;
    search_queries?: number;
    failing_rules?: string[];
    gaps?: number;
    types?: GapType[];
    reasons?: string[]; // plan_change: what the research controller found
  };
  feedback: string | null;
  decided_at: string | null;
  created_at: string;
}

export interface PlanDetail {
  plan: Plan;
  evaluations: RuleEvaluation[];
  approval: Approval | null;
}

export interface Rule {
  id: string;
  version: number;
  applies_to: string;
  severity: string;
  title: string;
  description: string;
  rationale: string;
}

const enc = encodeURIComponent;

export const workflowApi = {
  capabilities: (t: TokenGetter) => apiFetch<Capabilities>("/v1/system/capabilities", t),
  rules: (t: TokenGetter) => apiFetch<Rule[]>("/v1/rules", t),
  startRun: (t: TokenGetter, projectId: string, startFrom: StartFrom = "auto") =>
    apiFetch<Run>(`/v1/projects/${enc(projectId)}/runs`, t, {
      method: "POST",
      body: JSON.stringify({ start_from: startFrom }),
    }),
  listRuns: (t: TokenGetter, projectId: string) => apiFetch<Run[]>(`/v1/projects/${enc(projectId)}/runs`, t),
  runDetail: (t: TokenGetter, runId: string) => apiFetch<RunDetail>(`/v1/runs/${enc(runId)}`, t),
  cancelRun: (t: TokenGetter, runId: string) => apiFetch<Run>(`/v1/runs/${enc(runId)}/cancel`, t, { method: "POST" }),
  events: (t: TokenGetter, runId: string, afterId = 0) =>
    apiFetch<AgentEvent[]>(`/v1/runs/${enc(runId)}/events?after_id=${afterId}`, t),
  listPlans: (t: TokenGetter, projectId: string) => apiFetch<Plan[]>(`/v1/projects/${enc(projectId)}/plans`, t),
  planDetail: (t: TokenGetter, planId: string) => apiFetch<PlanDetail>(`/v1/plans/${enc(planId)}`, t),
  approvals: (t: TokenGetter, status: "pending" | "decided" | "all" = "pending") =>
    apiFetch<Approval[]>(`/v1/approvals?status=${status}`, t),
  decide: (t: TokenGetter, approvalId: string, decision: ApprovalDecision, feedback?: string, selectedGapId?: string) =>
    apiFetch<Approval>(`/v1/approvals/${enc(approvalId)}/decision`, t, {
      method: "POST",
      body: JSON.stringify({
        decision,
        feedback: feedback?.trim() || null,
        ...(selectedGapId ? { selected_gap_id: selectedGapId } : {}),
      }),
    }),
};

export function isActiveRun(run: Pick<Run, "status"> | null | undefined): boolean {
  return Boolean(run && ACTIVE_RUN_STATUSES.includes(run.status));
}

// ----------------------------------------------------------------------------- literature (Phase 4)

export type StartFrom = "auto" | "planning" | "literature" | "gaps" | "design" | "coding" | "analysis" | "report";

export interface PaperMeta {
  id: string;
  title: string;
  authors: { name: string }[];
  year: number | null;
  venue: string | null;
  doi: string | null;
  arxiv_id: string | null;
  url: string | null;
  open_access: boolean;
  license: string | null;
  citation_count: number | null;
  sources: string[];
  metadata_verified: boolean;
  verification: { method?: string; matched_title?: string | null; similarity?: number | null; detail?: string | null };
  fulltext_status: "pending" | "full_text" | "abstract_only" | "failed";
  page_count: number | null;
}

export interface QuotedItem {
  statement: string;
  quote: string;
  verified: boolean;
  evidence_id: string;
  page: number | null;
  stated_by_authors?: boolean;
}

export interface PaperAnalysis {
  id: string;
  status: "ok" | "failed";
  methodology: string | null;
  findings: QuotedItem[];
  limitations: QuotedItem[];
  conclusions: string | null;
  relevance_note: string | null;
  based_on: "abstract" | "full_text";
  model: string | null;
  error: string | null;
}

export interface ProjectPaper {
  paper: PaperMeta;
  relevance: number;
  rank: number;
  included: boolean;
  inclusion_reason: string;
  found_by: { source: string; query: string }[];
  analysis: PaperAnalysis | null;
}

export interface SearchLog {
  source: string;
  query: string;
  status: "ok" | "error" | "skipped";
  result_count: number;
  error: string | null;
  latency_ms: number | null;
}

export interface LiteratureReview {
  run_id: string | null;
  papers: ProjectPaper[];
  searches: SearchLog[];
  evaluations: RuleEvaluation[];
}

export type ClaimType = "consensus" | "contradiction" | "common_approach" | "finding";

export interface ClaimEvidence {
  id: string;
  paper_id: string;
  paper_title: string;
  paper_ref: string;
  kind: string;
  quote: string;
  page: number | null;
  verified: boolean;
  url: string | null;
  stance: "supports" | "contradicts";
}

export interface SynthesisClaim {
  id: string;
  position: number;
  text: string;
  claim_type: ClaimType;
  proposed_type: ClaimType;
  sub_question_ids: string[];
  evidence: ClaimEvidence[];
}

export interface SynthesisSummary {
  id: string;
  project_id: string;
  run_id: string | null;
  version: number;
  content: {
    overview: string;
    themes: { title: string; summary: string }[];
    open_questions: string[];
    actions: { claim: number; action: string; from?: string; to?: string; reason?: string; labels?: string[]; text?: string }[];
    repairs: string[][];
    evidence_count: number;
  };
  rules_passed: boolean;
  model: string | null;
  created_at: string;
}

export interface SynthesisDetail {
  synthesis: SynthesisSummary;
  claims: SynthesisClaim[];
  evaluations: RuleEvaluation[];
}

export interface EvidencePassage {
  chunk_id: number;
  paper_id: string;
  paper_title: string;
  paper_ref: string;
  section: string;
  page: number | null;
  content: string;
  url: string | null;
  semantic_similarity: number | null;
  keyword_rank: number | null;
  rrf_score: number;
}

export const literatureApi = {
  review: (t: TokenGetter, projectId: string) =>
    apiFetch<LiteratureReview>(`/v1/projects/${enc(projectId)}/literature`, t),
  abstract: (t: TokenGetter, projectId: string, paperId: string) =>
    apiFetch<{ abstract: string | null }>(`/v1/projects/${enc(projectId)}/papers/${enc(paperId)}/abstract`, t),
  syntheses: (t: TokenGetter, projectId: string) =>
    apiFetch<SynthesisSummary[]>(`/v1/projects/${enc(projectId)}/syntheses`, t),
  synthesis: (t: TokenGetter, synthesisId: string) => apiFetch<SynthesisDetail>(`/v1/syntheses/${enc(synthesisId)}`, t),
  searchEvidence: (t: TokenGetter, projectId: string, query: string, topK = 8) =>
    apiFetch<EvidencePassage[]>(`/v1/projects/${enc(projectId)}/evidence/search`, t, {
      method: "POST",
      body: JSON.stringify({ query, top_k: topK }),
    }),
};

export function paperLink(p: Pick<PaperMeta, "doi" | "arxiv_id" | "url">): string | null {
  if (p.doi) return `https://doi.org/${p.doi}`;
  if (p.arxiv_id) return `https://arxiv.org/abs/${p.arxiv_id}`;
  return p.url;
}

// ----------------------------------------------------------------------------- gaps (Phase 5)

export type GapType = "author_reported" | "inferred" | "candidate" | "no_prior_work_found";

export interface GapEvidenceItem extends Omit<ClaimEvidence, "stance"> {
  role: "supports" | "counter";
  author_stated: boolean;
}

export interface GapSearchResult {
  title: string;
  year: number | null;
  doi: string | null;
  arxiv_id: string | null;
  url: string | null;
  source: string;
  similarity: number;
  relation: "addresses" | "partially" | "unrelated" | null;
  addresses: boolean;
  reason: string;
}

export interface ResearchGap {
  id: string;
  position: number;
  title: string;
  description: string;
  rationale: string;
  gap_type: GapType;
  proposed_type: string;
  type_reason: string;
  sub_question_ids: string[];
  recency: { latest_supporting_year?: number | null; latest_related_year?: number | null; checked_on?: string };
  novelty_search: {
    queries?: string[];
    sources_ok?: string[];
    sources_failed?: string[];
    searched_at?: string;
    results?: GapSearchResult[];
    judged?: boolean;
  };
  addressed_by: number;
  evidence: GapEvidenceItem[];
  evaluations: RuleEvaluation[];
}

export interface GapSet {
  id: string;
  project_id: string;
  run_id: string | null;
  synthesis_id: string | null;
  version: number;
  status: "pending_selection" | "selected" | "superseded" | "rejected";
  selected_gap_id: string | null;
  revision_feedback: string | null;
  content: { summary?: string; actions?: { gap: number; action: string; field?: string; title?: string; labels?: string[] }[]; repairs?: string[][]; evidence_count?: number };
  rules_passed: boolean;
  model: string | null;
  created_at: string;
}

export interface GapSetDetail {
  gap_set: GapSet;
  gaps: ResearchGap[];
  evaluations: RuleEvaluation[];
  approval: Approval | null;
}

export const gapsApi = {
  list: (t: TokenGetter, projectId: string) => apiFetch<GapSet[]>(`/v1/projects/${enc(projectId)}/gap-sets`, t),
  detail: (t: TokenGetter, gapSetId: string) => apiFetch<GapSetDetail>(`/v1/gap-sets/${enc(gapSetId)}`, t),
};

// ----------------------------------------------------------------------------- experiments (Phase 6)

export interface ExperimentDesign {
  title: string;
  objective: string;
  hypotheses: { id: string; h0: string; h1: string; independent_variable: string; dependent_variable: string }[];
  independent_variables: { name: string; description: string; levels: string[] }[];
  dependent_variables: { name: string; metric: string }[];
  control: { name: string; description: string };
  treatments: { name: string; description: string }[];
  baselines: string[];
  datasets: { dataset_id: string; usage: string }[];
  metrics: { name: string; definition: string; higher_is_better: boolean }[];
  methodology: string[];
  statistical_test: string;
  budget: { max_minutes: number; seeds: number[] };
  threats_to_validity: string[];
  limitations_vs_gap: string;
  repairs?: string[][];
}

export interface Experiment {
  id: string;
  project_id: string;
  run_id: string | null;
  gap_id: string | null;
  version: number;
  status: "pending_approval" | "approved" | "superseded" | "rejected";
  content: ExperimentDesign;
  rules_passed: boolean;
  revision_feedback: string | null;
  model: string | null;
  created_at: string;
}

export interface Execution {
  id: string;
  code_id: string;
  kind: "smoke" | "full";
  attempt: number;
  status: "succeeded" | "failed" | "timeout" | "invalid_results" | "error";
  exit_code: number | null;
  stdout_tail: string;
  stderr_tail: string;
  results: { conditions: { name: string; seed: number; metrics: Record<string, number> }[]; notes?: string } | null;
  problems: string[];
  sandbox_id: string | null;
  provider: string;
  duration_ms: number | null;
  timeout_s: number;
  created_at: string;
}

export interface CodeSummary {
  id: string;
  version: number;
  status: Experiment["status"];
  ready: boolean;
  created_at: string;
}

export interface ExperimentDetail {
  experiment: Experiment;
  gap_title: string | null;
  evaluations: RuleEvaluation[];
  approval: Approval | null;
  code: CodeSummary[];
  latest_execution: Execution | null;
}

export interface CodeCitation {
  used_for: string;
  quote: string;
  verified: boolean;
  source: string | null;
  url: string | null;
  section: string | null;
}

export interface ExperimentCode {
  id: string;
  experiment_id: string;
  version: number;
  status: Experiment["status"];
  files: { path: string; content: string }[];
  entrypoint: string;
  notes: string;
  kb_citations: CodeCitation[];
  attempts: { attempt: number; problems: string[]; smoke: string }[];
  ready: boolean;
  revision_feedback: string | null;
  model: string | null;
  created_at: string;
}

export interface CodeDetail {
  code: ExperimentCode;
  evaluations: RuleEvaluation[];
  approval: Approval | null;
  executions: Execution[];
}

export const experimentsApi = {
  list: (t: TokenGetter, projectId: string) => apiFetch<Experiment[]>(`/v1/projects/${enc(projectId)}/experiments`, t),
  detail: (t: TokenGetter, id: string) => apiFetch<ExperimentDetail>(`/v1/experiments/${enc(id)}`, t),
  code: (t: TokenGetter, id: string) => apiFetch<CodeDetail>(`/v1/experiment-code/${enc(id)}`, t),
};

// ---------------------------------------------------------------- results analysis (Phase 7)

export interface Descriptive {
  condition: string;
  metric: string;
  unit: "item" | "seed";
  n: number;
  mean: number | null;
  sd: number | null;
  ci95_low: number | null;
  ci95_high: number | null;
  seed_values: Record<string, number | null>;
  seed_mean: number | null;
}

export interface Comparison {
  id: string;
  metric: string;
  control: string;
  treatment: string;
  higher_is_better: boolean;
  unit: "item" | "seed";
  n: number;
  control_mean: number | null;
  treatment_mean: number | null;
  mean_difference: number | null;
  difference_ci95_low: number | null;
  difference_ci95_high: number | null;
  relative_difference_pct: number | null;
  ratio: number | null;
  effect_size_dz: number | null;
  test: string | null;
  statistic: number | null;
  p_value: number | null;
  p_adjusted: number | null;
  wilcoxon_p?: number | null;
  discordant?: { control_only: number; treatment_only: number };
  note: string | null;
  direction: "higher" | "lower" | "no_difference";
  significant: boolean;
  treatment_better: boolean | null;
}

export interface ResultStatistics {
  alpha: number;
  correction: string;
  control: string;
  treatments: string[];
  metrics: string[];
  design_test: string;
  descriptives: Descriptive[];
  comparisons: Comparison[];
  warnings: string[];
  hypothesis_comparisons: Record<string, string[]>;
}

export interface HypothesisFinding {
  hypothesis_id: string;
  comparison_id: string;
  expected_direction: "increase" | "decrease" | "change";
  verdict: "supported" | "not_supported" | "inconclusive";
  interpretation: string;
}

export interface AnalysisContent {
  summary: string;
  findings: HypothesisFinding[];
  unexpected_outcomes: string[];
  limitations: string[];
  conclusions: string[];
  repairs: string[][];
}

export interface AnalysisSummary {
  id: string;
  version: number;
  execution_id: string;
  experiment_id: string;
  rules_passed: boolean;
  model: string | null;
  created_at: string;
}

export interface Analysis extends AnalysisSummary {
  project_id: string;
  run_id: string | null;
  statistics: ResultStatistics;
  content: AnalysisContent;
}

export interface AnalysisDetail {
  analysis: Analysis;
  experiment_title: string | null;
  experiment_version: number | null;
  design: ExperimentDesign | null;
  execution: Execution | null;
  evaluations: RuleEvaluation[];
}

export const resultsApi = {
  list: (t: TokenGetter, projectId: string) => apiFetch<AnalysisSummary[]>(`/v1/projects/${enc(projectId)}/analyses`, t),
  detail: (t: TokenGetter, id: string) => apiFetch<AnalysisDetail>(`/v1/analyses/${enc(id)}`, t),
};

// ---------------------------------------------------------------- reports (Phase 8)

export type ReportSectionName =
  | "abstract"
  | "introduction"
  | "related_work"
  | "research_gap"
  | "methodology"
  | "results"
  | "discussion"
  | "conclusion";

export interface ReportReference {
  number: number;
  key: string;
  paper_id: string | null;
  text: string;
  doi: string | null;
  url: string | null;
}

export interface ReportSummary {
  id: string;
  version: number;
  status: "pending_approval" | "approved" | "superseded" | "rejected";
  analysis_id: string | null;
  rules_passed: boolean;
  model: string | null;
  created_at: string;
}

export interface Report extends ReportSummary {
  project_id: string;
  run_id: string | null;
  content: Record<ReportSectionName | "title", string> & { repairs: string[][] };
  references_list: ReportReference[];
  revision_feedback: string | null;
}

export interface ReportProvenance {
  question: string | null;
  papers: number;
  databases: string[];
  design_version: number | null;
  design_title: string | null;
  code_version: number | null;
  execution: { provider: string; duration_ms: number | null; timeout_s: number } | null;
  analysis_version: number | null;
  run_seed: number | null;
}

export interface ReportDetail {
  report: Report;
  numbered: Record<ReportSectionName, string>;
  evaluations: RuleEvaluation[];
  approval: Approval | null;
  provenance: ReportProvenance;
  statistics: ResultStatistics;
}

export const reportsApi = {
  list: (t: TokenGetter, projectId: string) => apiFetch<ReportSummary[]>(`/v1/projects/${enc(projectId)}/reports`, t),
  detail: (t: TokenGetter, id: string) => apiFetch<ReportDetail>(`/v1/reports/${enc(id)}`, t),
  export: (t: TokenGetter, id: string, format: "pdf" | "docx") =>
    apiDownload(`/v1/reports/${enc(id)}/export?format=${format}`, t),
};

// ---------------------------------------------------------------- controller & energy (Phase 9)

export interface ControllerFinding {
  id: string;
  run_id: string | null;
  stage: string | null;
  kind: "failure" | "inconsistency" | "bias" | "quality" | "drift";
  severity: "info" | "warning" | "error";
  code: string;
  title: string;
  description: string;
  evidence: Record<string, unknown>;
  recommendation: string;
  status: "open" | "addressed" | "dismissed";
  approval_id: string | null;
  created_at: string;
}

export type RollbackTarget = "literature" | "gaps" | "design" | "coding" | "analysis" | "report";

export interface UsageBucket {
  calls: number;
  errors: number;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number;
}

export interface EnergyStage extends UsageBucket {
  stage: string;
  tokens: number;
  token_share: number;
  local_energy_kwh: number | null;
  local_emissions_kg: number | null;
  local_duration_s: number | null;
}

export interface EnergySummary {
  totals: {
    calls: number;
    errors: number;
    input_tokens: number;
    output_tokens: number;
    latency_ms: number;
    local_energy_kwh: number | null;
    local_emissions_kg: number | null;
    measured_jobs: number;
    sandbox_cpu_seconds: number | null;
  };
  stages: EnergyStage[];
  models: (UsageBucket & { model: string })[];
  runs: { run_id: string; status: string; created_at: string; tokens: number; calls: number }[];
  sandbox: {
    kind: string;
    status: string;
    duration_ms: number | null;
    cpu_seconds: number | null;
    peak_mem_mb: number | null;
    provider: string;
    created_at: string;
  }[];
  methods: Record<"tokens" | "latency" | "local_energy" | "llm_energy" | "sandbox", string>;
  recommendations: { kind: string; text: string }[];
}

export const controllerApi = {
  findings: (t: TokenGetter, projectId: string) =>
    apiFetch<ControllerFinding[]>(`/v1/projects/${enc(projectId)}/findings`, t),
  setStatus: (t: TokenGetter, id: string, status: ControllerFinding["status"]) =>
    apiFetch<ControllerFinding>(`/v1/findings/${enc(id)}`, t, { method: "PATCH", body: JSON.stringify({ status }) }),
  rollback: (t: TokenGetter, projectId: string, to: RollbackTarget) =>
    apiFetch<Run>(`/v1/projects/${enc(projectId)}/rollback`, t, { method: "POST", body: JSON.stringify({ to }) }),
  energy: (t: TokenGetter, projectId: string) => apiFetch<EnergySummary>(`/v1/projects/${enc(projectId)}/energy`, t),
};
