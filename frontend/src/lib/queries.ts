"use client";

import { useAuth } from "@clerk/nextjs";
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  api,
  kbApi,
  experimentsApi,
  controllerApi,
  reportsApi,
  resultsApi,
  gapsApi,
  literatureApi,
  workflowApi,
  isActiveRun,
  type AgentEvent,
  type ApprovalDecision,
  type ControllerFinding,
  type Project,
  type ProjectCreateInput,
  type ProjectListParams,
  type ProjectUpdateInput,
  type Run,
  type RollbackTarget,
  type StartFrom,
} from "@/lib/api";

export const PAGE_SIZE = 24;

export const queryKeys = {
  me: ["me"] as const,
  summary: ["summary"] as const,
  activity: ["activity"] as const,
  projects: (params: Omit<ProjectListParams, "offset" | "limit"> = {}) => ["projects", params] as const,
  project: (id: string) => ["project", id] as const,
  questions: (id: string) => ["project", id, "questions"] as const,
  audit: (id: string) => ["project", id, "audit"] as const,
};

function useToken() {
  const { getToken, isLoaded, isSignedIn } = useAuth();
  return { getToken, ready: isLoaded && Boolean(isSignedIn) };
}

export function useMe() {
  const { getToken, ready } = useToken();
  return useQuery({ queryKey: queryKeys.me, queryFn: () => api.me(getToken), enabled: ready });
}

export function useSummary() {
  const { getToken, ready } = useToken();
  return useQuery({ queryKey: queryKeys.summary, queryFn: () => api.summary(getToken), enabled: ready });
}

export function useActivity(limit = 12) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: [...queryKeys.activity, limit],
    queryFn: () => api.activity(getToken, limit),
    enabled: ready,
  });
}

export function useProjects(params: Omit<ProjectListParams, "offset" | "limit"> = {}) {
  const { getToken, ready } = useToken();
  return useInfiniteQuery({
    queryKey: queryKeys.projects(params),
    queryFn: ({ pageParam }) => api.listProjects(getToken, { ...params, limit: PAGE_SIZE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last) => {
      const next = last.offset + last.items.length;
      return next < last.total ? next : undefined;
    },
    placeholderData: keepPreviousData,
    enabled: ready,
  });
}

export function useRecentProjects(limit = 5) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["projects", "recent", limit],
    queryFn: () => api.listProjects(getToken, { limit }),
    enabled: ready,
  });
}

export function useProject(id: string) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: queryKeys.project(id),
    queryFn: () => api.getProject(getToken, id),
    enabled: ready && Boolean(id),
  });
}

export function useQuestions(id: string) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: queryKeys.questions(id),
    queryFn: () => api.listQuestions(getToken, id),
    enabled: ready && Boolean(id),
  });
}

export function useProjectAudit(id: string) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: queryKeys.audit(id),
    queryFn: () => api.projectAudit(getToken, id),
    enabled: ready && Boolean(id),
  });
}

/** Anything that changes a project invalidates lists, the summary and the activity feed. */
function useInvalidateProjectData() {
  const qc = useQueryClient();
  return (project?: Project | string) => {
    const id = typeof project === "string" ? project : project?.id;
    void qc.invalidateQueries({ queryKey: ["projects"] });
    void qc.invalidateQueries({ queryKey: queryKeys.summary });
    void qc.invalidateQueries({ queryKey: queryKeys.activity });
    if (id) void qc.invalidateQueries({ queryKey: ["project", id] });
  };
}

export function useCreateProject() {
  const { getToken } = useAuth();
  const invalidate = useInvalidateProjectData();
  return useMutation({
    mutationFn: (input: ProjectCreateInput) => api.createProject(getToken, input),
    onSuccess: (project) => invalidate(project),
  });
}

export function useUpdateProject(id: string) {
  const { getToken } = useAuth();
  const qc = useQueryClient();
  const invalidate = useInvalidateProjectData();
  return useMutation({
    mutationFn: (input: ProjectUpdateInput) => api.updateProject(getToken, id, input),
    onSuccess: (project) => {
      qc.setQueryData(queryKeys.project(id), project);
      invalidate(project);
    },
  });
}

export function useDeleteProject() {
  const { getToken } = useAuth();
  const qc = useQueryClient();
  const invalidate = useInvalidateProjectData();
  return useMutation({
    mutationFn: (id: string) => api.deleteProject(getToken, id),
    onSuccess: (_data, id) => {
      qc.removeQueries({ queryKey: ["project", id] });
      invalidate();
    },
  });
}

export function useReviseQuestion(id: string) {
  const { getToken } = useAuth();
  const invalidate = useInvalidateProjectData();
  return useMutation({
    mutationFn: (text: string) => api.reviseQuestion(getToken, id, text),
    onSuccess: () => invalidate(id),
  });
}

// ----------------------------------------------------------------------------- knowledge base

export function useKBStatus() {
  const { getToken, ready } = useToken();
  return useQuery({ queryKey: ["kb", "status"], queryFn: () => kbApi.status(getToken), enabled: ready });
}

export function useKBHistory() {
  const { getToken, ready } = useToken();
  return useQuery({ queryKey: ["kb", "history"], queryFn: () => kbApi.history(getToken), enabled: ready });
}

export function useKBHistoryItem(id: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["kb", "history", id],
    queryFn: () => kbApi.historyItem(getToken, id as string),
    enabled: ready && Boolean(id),
    staleTime: Infinity, // stored answers never change
  });
}

export function useKBAsk() {
  const { getToken } = useAuth();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ query, sources }: { query: string; sources?: string[] }) => kbApi.ask(getToken, query, sources),
    onSuccess: (answer) => {
      qc.setQueryData(["kb", "history", answer.id], answer);
      void qc.invalidateQueries({ queryKey: ["kb", "history"], exact: true });
    },
  });
}

// ----------------------------------------------------------------------------- workflows

const ACTIVE_POLL_MS = 1500;

export function useCapabilities() {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["capabilities"],
    queryFn: () => workflowApi.capabilities(getToken),
    enabled: ready,
    staleTime: 5 * 60_000,
  });
}

export function useRules() {
  const { getToken, ready } = useToken();
  return useQuery({ queryKey: ["rules"], queryFn: () => workflowApi.rules(getToken), enabled: ready, staleTime: Infinity });
}

/** What a run's progress looks like from the outside; a change means some stage produced new data. */
export function runsSignature(runs: Run[] | undefined): string {
  return (runs ?? []).map((r) => `${r.id}:${r.status}:${r.current_stage ?? ""}:${r.completed_through ?? ""}`).join("|");
}

export function useProjectRuns(projectId: string) {
  const { getToken, ready } = useToken();
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["project", projectId, "runs"],
    queryFn: async () => {
      const previous = qc.getQueryData<Run[]>(["project", projectId, "runs"]);
      const runs = await workflowApi.listRuns(getToken, projectId);
      // When the worker moves a run on (new stage, waiting for approval, finished), the stage views'
      // cached data (plans, gaps, experiments, report…) is out of date even if it is still "fresh".
      if (previous && runsSignature(previous) !== runsSignature(runs)) {
        void qc.invalidateQueries({
          predicate: (q) =>
            (q.queryKey[0] === "project" && q.queryKey[1] === projectId && q.queryKey[2] !== "runs") ||
            ["approvals", "plan", "gap-set", "experiment", "experiment-code", "report", "run"].includes(
              String(q.queryKey[0]),
            ),
        });
        void qc.invalidateQueries({ queryKey: ["projects"] });
        void qc.invalidateQueries({ queryKey: queryKeys.summary });
      }
      return runs;
    },
    enabled: ready && Boolean(projectId),
    // Poll only while a run is in progress.
    refetchInterval: (q) => (q.state.data?.some((r) => isActiveRun(r)) ? ACTIVE_POLL_MS : false),
  });
}

export function useRunDetail(runId: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["run", runId],
    queryFn: () => workflowApi.runDetail(getToken, runId as string),
    enabled: ready && Boolean(runId),
    refetchInterval: (q) => (isActiveRun(q.state.data?.run) ? ACTIVE_POLL_MS : false),
  });
}

/** Incremental event stream: fetches only events newer than the last one seen. */
export function useRunEvents(runId: string | null, active: boolean) {
  const { getToken, ready } = useToken();
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["run", runId, "events"],
    queryFn: async () => {
      const previous = qc.getQueryData<AgentEvent[]>(["run", runId, "events"]) ?? [];
      const after = previous.length ? previous[previous.length - 1].id : 0;
      const fresh = await workflowApi.events(getToken, runId as string, after);
      return fresh.length ? [...previous, ...fresh] : previous;
    },
    enabled: ready && Boolean(runId),
    refetchInterval: active ? ACTIVE_POLL_MS : false,
  });
}

/** `poll`: refetch while an agent may be producing a new version. */
export function useProjectPlans(projectId: string, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "plans"],
    queryFn: () => workflowApi.listPlans(getToken, projectId),
    enabled: ready && Boolean(projectId),
    refetchInterval: poll ? ACTIVE_POLL_MS : false,
  });
}

export function usePlanDetail(planId: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["plan", planId],
    queryFn: () => workflowApi.planDetail(getToken, planId as string),
    enabled: ready && Boolean(planId),
  });
}

export function useApprovals(status: "pending" | "decided" | "all" = "pending") {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["approvals", status],
    queryFn: () => workflowApi.approvals(getToken, status),
    enabled: ready,
    refetchInterval: status === "pending" ? 10_000 : false,
  });
}

function useInvalidateWorkflow() {
  const qc = useQueryClient();
  return (projectId?: string) => {
    void qc.invalidateQueries({ queryKey: ["approvals"] });
    void qc.invalidateQueries({ queryKey: ["run"] });
    void qc.invalidateQueries({ queryKey: ["plan"] });
    void qc.invalidateQueries({ queryKey: ["gap-set"] });
    void qc.invalidateQueries({ queryKey: ["experiment"] });
    void qc.invalidateQueries({ queryKey: ["experiment-code"] });
    void qc.invalidateQueries({ queryKey: ["report"] });
    void qc.invalidateQueries({ queryKey: queryKeys.summary });
    void qc.invalidateQueries({ queryKey: queryKeys.activity });
    void qc.invalidateQueries({ queryKey: ["projects"] });
    if (projectId) void qc.invalidateQueries({ queryKey: ["project", projectId] });
  };
}

export function useStartRun(projectId: string) {
  const { getToken } = useAuth();
  const invalidate = useInvalidateWorkflow();
  return useMutation({
    mutationFn: (startFrom: StartFrom = "auto") => workflowApi.startRun(getToken, projectId, startFrom),
    onSuccess: () => invalidate(projectId),
  });
}

export function useCancelRun(projectId: string) {
  const { getToken } = useAuth();
  const invalidate = useInvalidateWorkflow();
  return useMutation({
    mutationFn: (runId: string) => workflowApi.cancelRun(getToken, runId),
    onSuccess: () => invalidate(projectId),
  });
}

export function useDecide(projectId?: string) {
  const { getToken } = useAuth();
  const invalidate = useInvalidateWorkflow();
  return useMutation({
    mutationFn: ({
      approvalId,
      decision,
      feedback,
      selectedGapId,
    }: {
      approvalId: string;
      decision: ApprovalDecision;
      feedback?: string;
      selectedGapId?: string;
    }) => workflowApi.decide(getToken, approvalId, decision, feedback, selectedGapId),
    onSuccess: (a) => invalidate(projectId ?? a.project_id),
  });
}

// ----------------------------------------------------------------------------- literature (Phase 4)

/** `poll`: refetch while a run may be adding papers, analyses or a synthesis. */
export function useLiterature(projectId: string, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "literature"],
    queryFn: () => literatureApi.review(getToken, projectId),
    enabled: ready && Boolean(projectId),
    refetchInterval: poll ? 3000 : false,
  });
}

export function usePaperAbstract(projectId: string, paperId: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "paper", paperId, "abstract"],
    queryFn: () => literatureApi.abstract(getToken, projectId, paperId as string),
    enabled: ready && Boolean(paperId),
    staleTime: Infinity,
  });
}

export function useSyntheses(projectId: string, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "syntheses"],
    queryFn: () => literatureApi.syntheses(getToken, projectId),
    enabled: ready && Boolean(projectId),
    refetchInterval: poll ? 3000 : false,
  });
}

export function useSynthesisDetail(synthesisId: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["synthesis", synthesisId],
    queryFn: () => literatureApi.synthesis(getToken, synthesisId as string),
    enabled: ready && Boolean(synthesisId),
  });
}

export function useEvidenceSearch(projectId: string) {
  const { getToken } = useAuth();
  return useMutation({
    mutationFn: (query: string) => literatureApi.searchEvidence(getToken, projectId, query),
  });
}

// ----------------------------------------------------------------------------- gaps (Phase 5)

export function useGapSets(projectId: string, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "gap-sets"],
    queryFn: () => gapsApi.list(getToken, projectId),
    enabled: ready && Boolean(projectId),
    refetchInterval: poll ? 3000 : false,
  });
}

export function useGapSetDetail(gapSetId: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["gap-set", gapSetId],
    queryFn: () => gapsApi.detail(getToken, gapSetId as string),
    enabled: ready && Boolean(gapSetId),
  });
}

// ----------------------------------------------------------------------------- experiments (Phase 6)

export function useExperiments(projectId: string, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "experiments"],
    queryFn: () => experimentsApi.list(getToken, projectId),
    enabled: ready && Boolean(projectId),
    refetchInterval: poll ? 3000 : false,
  });
}

export function useExperimentDetail(id: string | null, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["experiment", id],
    queryFn: () => experimentsApi.detail(getToken, id as string),
    enabled: ready && Boolean(id),
    refetchInterval: poll ? 3000 : false,
  });
}

export function useAnalyses(projectId: string, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "analyses"],
    queryFn: () => resultsApi.list(getToken, projectId),
    enabled: ready && Boolean(projectId),
    refetchInterval: poll ? 3000 : false,
  });
}

export function useAnalysisDetail(id: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["analysis", id],
    queryFn: () => resultsApi.detail(getToken, id as string),
    enabled: ready && Boolean(id),
  });
}

export function useReports(projectId: string, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "reports"],
    queryFn: () => reportsApi.list(getToken, projectId),
    enabled: ready && Boolean(projectId),
    refetchInterval: poll ? 3000 : false,
  });
}

export function useReportDetail(id: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["report", id],
    queryFn: () => reportsApi.detail(getToken, id as string),
    enabled: ready && Boolean(id),
  });
}

/** Download a report export (PDF or DOCX) with the session token. */
export function useReportExport() {
  const { getToken } = useToken();
  return (id: string, format: "pdf" | "docx") => reportsApi.export(getToken, id, format);
}

export function useFindings(projectId: string, poll = false) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "findings"],
    queryFn: () => controllerApi.findings(getToken, projectId),
    enabled: ready && Boolean(projectId),
    refetchInterval: poll ? 3000 : false,
  });
}

export function useSetFindingStatus(projectId: string) {
  const { getToken } = useAuth();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: string; status: ControllerFinding["status"] }) => controllerApi.setStatus(getToken, id, status),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["project", projectId, "findings"] }),
  });
}

export function useRollback(projectId: string) {
  const { getToken } = useAuth();
  const invalidate = useInvalidateWorkflow();
  return useMutation({
    mutationFn: (to: RollbackTarget) => controllerApi.rollback(getToken, projectId, to),
    onSuccess: () => invalidate(projectId),
  });
}

export function useEnergy(projectId: string) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["project", projectId, "energy"],
    queryFn: () => controllerApi.energy(getToken, projectId),
    enabled: ready && Boolean(projectId),
  });
}

export function useCodeDetail(id: string | null) {
  const { getToken, ready } = useToken();
  return useQuery({
    queryKey: ["experiment-code", id],
    queryFn: () => experimentsApi.code(getToken, id as string),
    enabled: ready && Boolean(id),
  });
}
