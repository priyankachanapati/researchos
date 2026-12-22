import type { ActivityEntry, DashboardSummary, Project } from "@/lib/api";

export function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: "6f1c1f3e-1111-4a3a-9b7e-1234567890ab",
    title: "Hybrid retrieval for documentation RAG",
    description: "Context",
    domain: "ai_ml",
    status: "draft",
    current_stage: null,
    created_at: "2026-12-20T10:00:00Z",
    updated_at: "2026-12-21T10:00:00Z",
    research_question: {
      id: "q1",
      version: 2,
      text: "Does reciprocal-rank fusion improve faithfulness?",
      created_at: "2026-12-21T10:00:00Z",
    },
    ...overrides,
  };
}

export const summary: DashboardSummary = {
  total_projects: 7,
  by_status: { draft: 4, active: 0, paused: 1, completed: 0, archived: 2 },
  research_question_versions: 11,
  last_activity_at: new Date().toISOString(),
};

export const activity: ActivityEntry[] = [
  {
    id: 3,
    occurred_at: new Date().toISOString(),
    actor_type: "system",
    actor_id: "clerk-webhook",
    action: "delete",
    entity_type: "projects",
    entity_id: "p-deleted",
    project_id: "p-deleted",
    project_title: null,
    diff: {},
  },
  {
    id: 2,
    occurred_at: new Date().toISOString(),
    actor_type: "user",
    actor_id: "user_1",
    action: "update",
    entity_type: "projects",
    entity_id: "p1",
    project_id: "p1",
    project_title: "Live project",
    diff: { status: { old: "draft", new: "archived" } },
  },
];
