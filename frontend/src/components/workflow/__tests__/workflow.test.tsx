import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeApproval, makePlan, makeProject } from "@/__tests__/fixtures";
import type { AgentEvent, RuleEvaluation, Run } from "@/lib/api";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const decideMutate = vi.fn();
const startMutate = vi.fn();
let agentsEnabled = true;
vi.mock("@/lib/queries", () => ({
  useDecide: () => ({ mutate: decideMutate, isPending: false }),
  useStartRun: () => ({ mutate: startMutate, isPending: false }),
  useCancelRun: () => ({ mutate: vi.fn(), isPending: false }),
  useProjectPlans: () => ({ data: [] }),
  useExperiments: () => ({ data: [] }),
  useCapabilities: () => ({ isPending: false, data: { agents_enabled: agentsEnabled, agent_model: null, kb_answers_enabled: false } }),
}));

const { ApprovalPanel } = await import("@/components/workflow/approval-panel");
const { RuleTrace } = await import("@/components/workflow/rule-trace");
const { RunControl, startBlocker } = await import("@/components/workflow/run-control");
const { EventTimeline } = await import("@/components/workflow/event-timeline");
const { PlanDocument } = await import("@/components/workflow/plan-document");
const { PipelineRail } = await import("@/components/research/pipeline-rail");

beforeEach(() => {
  vi.clearAllMocks();
  agentsEnabled = true;
});

function run(overrides: Partial<Run> = {}): Run {
  return {
    id: "run-1",
    project_id: "p",
    status: "waiting_approval",
    current_stage: "planning",
    completed_through: null,
    question_version: 1,
    seed: 42,
    config: {},
    error: null,
    started_at: null,
    finished_at: null,
    created_at: new Date().toISOString(),
    ...overrides,
  };
}

describe("ApprovalPanel", () => {
  it("approves a compliant plan", async () => {
    const user = userEvent.setup();
    render(<ApprovalPanel plan={makePlan()} approval={makeApproval()} />);
    await user.click(screen.getByRole("button", { name: /Approve plan/ }));
    expect(decideMutate.mock.calls[0][0]).toEqual({ approvalId: "appr-1", decision: "approve", feedback: undefined });
  });

  it("requires feedback before requesting a revision", async () => {
    const user = userEvent.setup();
    render(<ApprovalPanel plan={makePlan()} approval={makeApproval()} />);
    await user.click(screen.getByRole("button", { name: /Request changes/ }));
    const send = screen.getByRole("button", { name: "Send for revision" });
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText(/What should the planning agent change/), "Add a latency objective");
    await user.click(send);
    expect(decideMutate.mock.calls[0][0]).toMatchObject({ decision: "request_revision", feedback: "Add a latency objective" });
  });

  it("blocks approval when a blocking rule failed (APPROVAL-001)", () => {
    render(<ApprovalPanel plan={makePlan({ rules_passed: false })} approval={makeApproval()} />);
    expect(screen.getByRole("button", { name: /Approve plan/ })).toBeDisabled();
    expect(screen.getByText(/blocked by rule APPROVAL-001/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Request changes/ })).toBeEnabled();
  });

  it("shows the recorded decision once decided", () => {
    render(
      <ApprovalPanel
        plan={makePlan({ status: "superseded" })}
        approval={makeApproval({ status: "revision_requested", feedback: "Narrow the scope", decided_at: new Date().toISOString() })}
      />,
    );
    expect(screen.getByText("Revision requested")).toBeInTheDocument();
    expect(screen.getByText("Narrow the scope")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("RuleTrace", () => {
  const evals: RuleEvaluation[] = [
    { rule_id: "PLAN-001", rule_version: 1, title: "Objectives present", passed: true, severity: "error", explanation: "3 objectives.", details: {} },
    { rule_id: "PLAN-003", rule_version: 1, title: "Required stages", passed: false, severity: "error", explanation: "Missing: coding.", details: {} },
    { rule_id: "PLAN-006", rule_version: 1, title: "Risks listed", passed: false, severity: "warning", explanation: "No risks.", details: {} },
  ];
  it("summarises verdicts and lists failures first", () => {
    render(<RuleTrace evaluations={evals} />);
    expect(screen.getByText("1/3")).toBeInTheDocument();
    expect(screen.getByText(/1 blocking, 1 warning/)).toBeInTheDocument();
    const ids = screen.getAllByText(/^PLAN-00\d$/).map((n) => n.textContent);
    expect(ids).toEqual(["PLAN-003", "PLAN-006", "PLAN-001"]);
  });
});

describe("RunControl", () => {
  it("explains why research cannot start without a configured model", () => {
    agentsEnabled = false;
    render(<RunControl project={makeProject()} runs={[]} loading={false} />);
    expect(screen.getByRole("button", { name: /Start research/ })).toBeDisabled();
    expect(screen.getByText(/GROQ_API_KEY/)).toBeInTheDocument();
  });

  it("starts a run and links to the plan while waiting for approval", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<RunControl project={makeProject()} runs={[]} loading={false} />);
    await user.click(screen.getByRole("button", { name: /Start research/ }));
    expect(startMutate).toHaveBeenCalledTimes(1);
    rerender(<RunControl project={makeProject()} runs={[run()]} loading={false} />);
    expect(screen.getByRole("link", { name: /ready for your review/ })).toHaveAttribute("href", `/projects/${makeProject().id}/plan`);
    expect(screen.getByRole("button", { name: /Cancel run/ })).toBeInTheDocument();
  });

  it("start guard covers missing question, archived project and active runs", () => {
    expect(startBlocker(makeProject({ research_question: null }), true, undefined)).toMatch(/research question/);
    expect(startBlocker(makeProject({ status: "archived" }), true, undefined)).toMatch(/Restore/);
    expect(startBlocker(makeProject(), true, run({ status: "running" }))).toMatch(/already running/);
    expect(startBlocker(makeProject(), true, run({ status: "completed" }))).toBeNull();
  });
});

describe("EventTimeline", () => {
  it("renders recorded events in order with agent and type", () => {
    const events: AgentEvent[] = [
      { id: 1, run_id: "r", stage: null, agent: "workflow-engine", type: "run.queued", message: "Run queued", payload: {}, created_at: "2026-12-22T10:00:00Z" },
      { id: 2, run_id: "r", stage: "planning", agent: "planning-agent", type: "plan.created", message: "Drafted plan v1", payload: {}, created_at: "2026-12-22T10:00:05Z" },
    ];
    render(<EventTimeline events={events} />);
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Run queued");
    expect(items[1]).toHaveTextContent("planning-agent");
    expect(items[1]).toHaveTextContent("plan.created");
  });
});

describe("PlanDocument", () => {
  it("renders the stored plan content", () => {
    render(<PlanDocument content={makePlan().content} />);
    expect(screen.getByRole("heading", { name: "Hybrid retrieval for RAG faithfulness" })).toBeInTheDocument();
    expect(screen.getByText("Measure faithfulness gains")).toBeInTheDocument();
    expect(screen.getByText("hybrid retrieval RAG faithfulness")).toBeInTheDocument();
    expect(screen.getByText(/Use held-out splits/)).toBeInTheDocument();
  });
});

describe("PipelineRail with run state", () => {
  it("shows the waiting checkpoint on the active stage", () => {
    render(<PipelineRail activeStage="planning" waiting domain="ai_ml" />);
    expect(screen.getByText("Waiting for your approval")).toBeInTheDocument();
    expect(screen.getAllByText("Not started")).toHaveLength(7);
  });

  it("marks stages complete through the last approved stage", () => {
    render(<PipelineRail completedThrough="planning" domain="ai_ml" />);
    expect(screen.getAllByText("Complete")).toHaveLength(1);
    expect(screen.getAllByText("Not started")).toHaveLength(7);
  });
});
