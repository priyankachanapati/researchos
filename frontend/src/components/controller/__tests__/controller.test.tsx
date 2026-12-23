import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeApproval, makePlan, makeProject } from "@/__tests__/fixtures";
import type { ControllerFinding, EnergyStage, Run } from "@/lib/api";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const setStatus = vi.fn();
const rollbackMutate = vi.fn();
const decideMutate = vi.fn();
let findings: ControllerFinding[] = [];
vi.mock("@/lib/queries", () => ({
  useFindings: () => ({ isPending: false, data: findings }),
  useSetFindingStatus: () => ({ mutate: setStatus, isPending: false }),
  useRollback: () => ({ mutate: rollbackMutate, isPending: false }),
  useDecide: () => ({ mutate: decideMutate, isPending: false }),
  useStartRun: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelRun: () => ({ mutate: vi.fn(), isPending: false }),
  useProjectPlans: () => ({ data: [] }),
  useExperiments: () => ({ data: [] }),
  useCapabilities: () => ({ isPending: false, data: { agents_enabled: true, agent_model: "x", kb_answers_enabled: false } }),
}));

const { ControllerPanel } = await import("@/components/controller/controller-panel");
const { TokenBars } = await import("@/components/energy/token-bars");
const { formatWh, formatGrams } = await import("@/app/(app)/projects/[id]/energy/energy-view");
const { ApprovalPanel } = await import("@/components/workflow/approval-panel");
const { RunControl } = await import("@/components/workflow/run-control");

const finding = (o: Partial<ControllerFinding> = {}): ControllerFinding => ({
  id: "f1", run_id: "r1", stage: "synthesis", kind: "quality", severity: "error", code: "CTL-QUAL-001",
  title: "Enough papers", description: "Only 4 paper(s) are included (at least 6 expected).", evidence: {},
  recommendation: "Broaden the search queries and scope in a revised plan.", status: "open", approval_id: null,
  created_at: new Date().toISOString(), ...o,
});

beforeEach(() => {
  vi.clearAllMocks();
  findings = [];
});

describe("ControllerPanel", () => {
  it("lists open findings with their recommendation and lets you dismiss them", async () => {
    findings = [finding(), finding({ id: "f2", kind: "bias", severity: "warning", code: "CTL-BIAS-003", title: "Preprint share", status: "dismissed" })];
    const user = userEvent.setup();
    render(<ControllerPanel projectId="p1" runActive={false} />);
    expect(screen.getByText("1 open finding")).toBeInTheDocument();
    expect(screen.getByText(/Broaden the search queries/)).toBeInTheDocument();
    expect(screen.queryByText("Preprint share")).not.toBeInTheDocument(); // closed findings hidden by default
    await user.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(setStatus.mock.calls[0][0]).toEqual({ id: "f1", status: "dismissed" });
    await user.click(screen.getByRole("button", { name: "Show all" }));
    expect(screen.getByText("Preprint share")).toBeInTheDocument();
  });

  it("rolls back only after confirmation and never during an active run", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<ControllerPanel projectId="p1" runActive={true} />);
    expect(screen.getByRole("button", { name: /Roll back/ })).toBeDisabled();
    rerender(<ControllerPanel projectId="p1" runActive={false} />);
    await user.click(screen.getByRole("button", { name: /Roll back/ }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Superseded: the approved design, code and report/)).toBeInTheDocument();
    expect(rollbackMutate).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: /Roll back and redo/ }));
    expect(rollbackMutate.mock.calls[0][0]).toBe("design");
  });
});

describe("energy", () => {
  it("formats tiny estimates honestly", () => {
    expect(formatWh(4.79e-6)).toBe("4.79 mWh");
    expect(formatWh(0.0123)).toBe("12.3 Wh");
    expect(formatWh(null)).toBe("–");
    expect(formatGrams(3.2e-6)).toBe("3.20 mg CO₂e");
    expect(formatGrams(0.0042)).toBe("4.20 g CO₂e");
  });

  it("shows tokens per stage with an exact tooltip", () => {
    const stage = (s: string, tokens: number): EnergyStage => ({
      stage: s, calls: 2, errors: 1, input_tokens: tokens - 100, output_tokens: 100, latency_ms: 2500, tokens,
      token_share: tokens / 3000, local_energy_kwh: null, local_emissions_kg: null, local_duration_s: null,
    });
    render(<TokenBars stages={[stage("literature", 2000), stage("report", 1000), stage("gaps", 0)]} />);
    expect(screen.getByText("2,000 · 67%")).toBeInTheDocument();
    expect(screen.queryByText(/Gap/)).not.toBeInTheDocument(); // stages without tokens are not drawn
    fireEvent.mouseEnter(screen.getByText("2,000 · 67%").closest("li")!);
    expect(screen.getByRole("tooltip")).toHaveTextContent("1,900 in · 100 out · 2 calls (1 failed)");
  });
});

describe("plan change", () => {
  it("explains the controller's proposal at the plan gate", async () => {
    const user = userEvent.setup();
    render(
      <ApprovalPanel
        plan={makePlan({ status: "pending_approval", rules_passed: true })}
        approval={makeApproval({ gate: "plan_change", summary: { reasons: ["CTL-QUAL-001 Enough papers: Only 4 paper(s)."] } })}
      />,
    );
    expect(screen.getByText("The research controller proposes this plan change")).toBeInTheDocument();
    expect(screen.getByText(/Only 4 paper/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Approve plan/ }));
    expect(decideMutate.mock.calls[0][0]).toMatchObject({ decision: "approve" });
  });

  it("run card points to the plan when the controller waits for a decision", () => {
    const project = makeProject({ status: "active" });
    const run: Run = {
      id: "r1", project_id: project.id, status: "waiting_approval", current_stage: "planning", completed_through: "synthesis",
      question_version: project.research_question!.version, seed: 1, config: {}, error: null, started_at: null, finished_at: null,
      created_at: new Date().toISOString(),
    };
    render(<RunControl project={project} runs={[run]} loading={false} />);
    expect(screen.getByRole("link", { name: /controller proposes a plan change/ })).toHaveAttribute("href", `/projects/${project.id}/plan`);
  });
});
