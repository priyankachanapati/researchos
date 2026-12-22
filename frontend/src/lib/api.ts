/**
 * Typed client for the ResearchOS FastAPI backend.
 * The Clerk session token is attached as a Bearer token; the backend verifies it
 * against Clerk's JWKS and enforces ownership + Postgres RLS.
 */

export type ProjectStatus = "draft" | "active" | "paused" | "completed" | "archived";
export type ResearchStage =
  | "planning"
  | "literature"
  | "synthesis"
  | "gaps"
  | "experiment_design"
  | "coding"
  | "results"
  | "report";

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
  domain: "ai_ml" | "general";
  status: ProjectStatus;
  current_stage: ResearchStage | null;
  created_at: string;
  updated_at: string;
  research_question: ResearchQuestion | null;
}

export interface ProjectList {
  items: Project[];
  limit: number;
  offset: number;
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

export const api = {
  me: (t: TokenGetter) => apiFetch<Me>("/v1/me", t),
  listProjects: (t: TokenGetter) => apiFetch<ProjectList>("/v1/projects", t),
};
