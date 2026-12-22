import type { ActivityEntry, Approval, DashboardSummary, Plan, Project } from "@/lib/api";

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
  active_runs: 1,
  pending_approvals: 2,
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

export function makePlan(overrides: Partial<Plan> = {}): Plan {
  return {
    id: "plan-1",
    project_id: "6f1c1f3e-1111-4a3a-9b7e-1234567890ab",
    run_id: "run-1",
    version: 1,
    status: "pending_approval",
    author_type: "agent",
    author_id: "planning-agent",
    based_on: null,
    revision_feedback: null,
    rules_passed: true,
    created_at: "2026-12-22T10:00:00Z",
    content: {
      title: "Hybrid retrieval for RAG faithfulness",
      research_question: "Does hybrid retrieval improve RAG answer faithfulness?",
      summary: "Compare dense, sparse and fused retrieval.",
      objectives: [{ id: "O1", statement: "Measure faithfulness gains", success_criteria: ["Report RAGAS faithfulness"] }],
      sub_questions: [{ id: "SQ1", question: "Which fusion method works best?", objective_ids: ["O1"] }],
      stages: [{ stage: "planning", goal: "Plan the study", tasks: ["Draft plan"], outputs: ["Plan"], objective_ids: ["O1"] }],
      search_queries: ["hybrid retrieval RAG faithfulness"],
      scope: { in_scope: ["Open-source retrievers"], out_of_scope: ["Proprietary APIs"] },
      resources: [{ type: "dataset", name: "BEIR", purpose: "Benchmark" }],
      expected_outcomes: ["A ranked comparison"],
      risks: [{ risk: "Dataset leakage", mitigation: "Use held-out splits" }],
      assumptions: ["Compute is limited to one GPU"],
    },
    ...overrides,
  };
}

export function makeApproval(overrides: Partial<Approval> = {}): Approval {
  return {
    id: "appr-1",
    project_id: "6f1c1f3e-1111-4a3a-9b7e-1234567890ab",
    project_title: "Hybrid RAG",
    run_id: "run-1",
    gate: "plan",
    target_type: "research_plan",
    target_id: "plan-1",
    target_version: 1,
    status: "pending",
    summary: { title: "Hybrid retrieval for RAG faithfulness", objectives: 1, stages: 1, search_queries: 1, failing_rules: [] },
    feedback: null,
    decided_at: null,
    created_at: "2026-12-22T10:00:00Z",
    ...overrides,
  };
}
