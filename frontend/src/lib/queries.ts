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
  type Project,
  type ProjectCreateInput,
  type ProjectListParams,
  type ProjectUpdateInput,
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
