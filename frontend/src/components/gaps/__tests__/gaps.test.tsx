import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeApproval, makePlan, makeProject } from "@/__tests__/fixtures";
import type { GapSetDetail, ResearchGap, Run } from "@/lib/api";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const decideMutate = vi.fn();
const startMutate = vi.fn();
let plans: ReturnType<typeof makePlan>[] = [];
let experiments: { id: string; status: string; run_id: string }[] = [];
vi.mock("@/lib/queries", () => ({
  useDecide: () => ({ mutate: decideMutate, isPending: false }),
  useProjectPlans: () => ({ data: plans }),
  useExperiments: () => ({ data: experiments }),
  useStartRun: () => ({ mutate: startMutate, isPending: false }),
  useCancelRun: () => ({ mutate: vi.fn(), isPending: false }),
  useCapabilities: () => ({ isPending: false, data: { agents_enabled: true, agent_model: "x", kb_answers_enabled: true } }),
}));

const { GapCard } = await import("@/components/gaps/gap-card");
const { GapSelection } = await import("@/components/gaps/gap-selection");
const { RunControl } = await import("@/components/workflow/run-control");

beforeEach(() => {
  vi.clearAllMocks();
  plans = [];
});

function gap(o: Partial<ResearchGap> = {}): ResearchGap {
  return {
    id: "g1", position: 1, title: "Latency cost of fusion", description: "Latency of RRF at scale is unmeasured.",
    rationale: "Two papers note it.", gap_type: "no_prior_work_found", proposed_type: "candidate",
    type_reason: "Recurs across 2 papers; a targeted search in arxiv, openalex on 2026-12-23 (1 queries) found no work addressing it. This is bounded by those sources and that date; it is not a claim of novelty.",
    sub_question_ids: ["Q4"], recency: { latest_supporting_year: 2026, latest_related_year: 2025, checked_on: "2026-12-23" },
    novelty_search: {
      queries: ["rrf latency large corpus"], sources_ok: ["arxiv", "openalex"], sources_failed: ["semantic_scholar"],
      searched_at: "2026-12-23", judged: true,
      results: [{ title: "Efficient fusion", year: 2025, doi: "10.1/x", arxiv_id: null, url: null, source: "openalex", similarity: 0.8123, relation: "unrelated", addresses: false, reason: "Different setting." }],
    },
    addressed_by: 0,
    evidence: [
      { id: "e1", paper_id: "p1", paper_title: "A", paper_ref: "Nautiyal et al. (2026)", kind: "limitation_quote", quote: "latency was not measured at scale", page: 6, verified: true, url: "https://doi.org/10.1/a", role: "supports", author_stated: true },
      { id: "e2", paper_id: "p2", paper_title: "B", paper_ref: "Wu & Lin (2026)", kind: "finding_quote", quote: "fusion is cheap", page: null, verified: true, url: null, role: "counter", author_stated: false },
    ],
    evaluations: [{ rule_id: "GAP-006", rule_version: 1, title: "Recent supporting evidence", passed: false, severity: "warning", explanation: "The newest supporting paper is old.", details: {} }],
    ...o,
  };
}

describe("GapCard", () => {
  it("shows the rule-assigned type, why, and that the model proposed something else", () => {
    render(<GapCard gap={gap()} />);
    expect(screen.getByText("No prior work found (search-bounded)")).toBeInTheDocument();
    expect(screen.getByText(/proposed as candidate gap, assigned by the rules/)).toBeInTheDocument();
    expect(screen.getByText(/it is not a claim of novelty/)).toBeInTheDocument();
    expect(screen.getByText("stated by the authors")).toBeInTheDocument();
    expect(screen.getByText("Counter-evidence (1)")).toBeInTheDocument();
    expect(screen.getByText(/GAP-006: The newest supporting paper is old/)).toBeInTheDocument();
  });

  it("reveals the logged targeted search", async () => {
    const user = userEvent.setup();
    render(<GapCard gap={gap()} />);
    await user.click(screen.getByRole("button", { name: /Targeted search: 0 address it, 0 partly, of 1/ }));
    expect(screen.getByText(/Searched 2026-12-23 in arXiv, OpenAlex \(failed: Semantic Scholar\)/)).toBeInTheDocument();
    expect(screen.getByText(/Does not address it: Different setting\./)).toBeInTheDocument();
    expect(screen.getByText(/metadata not\s+verified/)).toBeInTheDocument();
  });
});

function detail(o: Partial<GapSetDetail> = {}): GapSetDetail {
  return {
    gap_set: { id: "s1", project_id: "p", run_id: "r", synthesis_id: "y", version: 1, status: "pending_selection", selected_gap_id: null, revision_feedback: null, content: {}, rules_passed: true, model: "groq/x", created_at: new Date().toISOString() },
    gaps: [gap(), gap({ id: "g2", position: 2, title: "Small corpora", gap_type: "author_reported", proposed_type: "author_reported" })],
    evaluations: [],
    approval: makeApproval({ id: "ap-gap", gate: "gap", target_id: "s1" }),
    ...o,
  };
}

describe("GapSelection", () => {
  it("requires choosing a gap before approving, and sends the chosen id", async () => {
    const user = userEvent.setup();
    render(<GapSelection detail={detail()} />);
    const select = screen.getByRole("button", { name: /Select this gap/ });
    expect(select).toBeDisabled();
    await user.click(screen.getByLabelText(/G2: Small corpora/));
    await user.click(select);
    expect(decideMutate.mock.calls[0][0]).toEqual({ approvalId: "ap-gap", decision: "approve", feedback: undefined, selectedGapId: "g2" });
  });

  it("asks for feedback before requesting different gaps", async () => {
    const user = userEvent.setup();
    render(<GapSelection detail={detail()} />);
    await user.click(screen.getByRole("button", { name: /Request different gaps/ }));
    const send = screen.getByRole("button", { name: "Send for revision" });
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText(/What should the gap agent change/), "Focus on latency");
    await user.click(send);
    expect(decideMutate.mock.calls[0][0]).toMatchObject({ decision: "request_revision", feedback: "Focus on latency", selectedGapId: undefined });
  });

  it("shows the decision once made", () => {
    render(
      <GapSelection
        detail={detail({
          gap_set: { ...detail().gap_set, status: "selected", selected_gap_id: "g2" },
          approval: makeApproval({ gate: "gap", status: "approved", decided_at: new Date().toISOString() }),
        })}
      />,
    );
    expect(screen.getByText("Gap selected")).toBeInTheDocument();
    expect(screen.getByText("G2: Small corpora")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("RunControl after a synthesis", () => {
  const project = makeProject({ status: "paused" });
  const run = (o: Partial<Run> = {}): Run => ({
    id: "run-1", project_id: project.id, status: "completed", current_stage: "synthesis", completed_through: "synthesis",
    question_version: project.research_question!.version, seed: 1, config: {}, error: null, started_at: null,
    finished_at: null, created_at: new Date().toISOString(), ...o,
  });

  it("continues with gap identification, or redoes earlier stages", async () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    const user = userEvent.setup();
    render(<RunControl project={project} runs={[run()]} loading={false} />);
    await user.click(screen.getByRole("button", { name: /Continue: gap identification/ }));
    expect(startMutate.mock.calls[0][0]).toBe("gaps");
    await user.click(screen.getByRole("button", { name: /Redo an earlier stage/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Redo literature review" }));
    expect(startMutate.mock.calls[1][0]).toBe("literature");
  });

  it("points the waiting banner at the gaps tab during gap selection", () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    render(<RunControl project={project} runs={[run({ status: "waiting_approval", current_stage: "gaps" })]} loading={false} />);
    expect(screen.getByRole("link", { name: /Research gaps are ready/ })).toHaveAttribute("href", `/projects/${project.id}/gaps`);
  });
});


describe("next step after a selected gap and an approved design", () => {
  const project = makeProject({ status: "paused" });
  const run = (o: Partial<Run> = {}): Run => ({
    id: "run-1", project_id: project.id, status: "completed", current_stage: "coding", completed_through: "coding",
    question_version: project.research_question!.version, seed: 1, config: {}, error: null, started_at: null,
    finished_at: null, created_at: new Date().toISOString(), ...o,
  });

  it("continues to the analysis after a run and offers every earlier stage to redo", async () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    experiments = [{ id: "e1", status: "approved", run_id: "run-1" }];
    const user = userEvent.setup();
    render(<RunControl project={project} runs={[run()]} loading={false} />);
    expect(screen.getByRole("link", { name: "See the results" })).toHaveAttribute("href", `/projects/${project.id}/experiment`);
    await user.click(screen.getByRole("button", { name: /Continue: results analysis/ }));
    expect(startMutate.mock.calls[0][0]).toBe("analysis");
    await user.click(screen.getByRole("button", { name: /Redo an earlier stage/ }));
    const items = (await screen.findAllByRole("menuitem")).map((i) => i.textContent);
    expect(items).toEqual([
      "Re-run code & experiment",
      "Redo experiment design",
      "Redo gap identification",
      "Redo literature review",
      "Re-plan",
    ]);
  });

  it("continues to the report once results are analysed and links to the Results tab", async () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    experiments = [{ id: "e1", status: "approved", run_id: "run-1" }];
    const user = userEvent.setup();
    render(<RunControl project={project} runs={[run({ current_stage: "results", completed_through: "results" })]} loading={false} />);
    expect(screen.getByRole("link", { name: "See the results" })).toHaveAttribute("href", `/projects/${project.id}/results`);
    await user.click(screen.getByRole("button", { name: /Continue: report/ }));
    expect(startMutate.mock.calls[0][0]).toBe("report");
    await user.click(screen.getByRole("button", { name: /Redo an earlier stage/ }));
    const items = (await screen.findAllByRole("menuitem")).map((i) => i.textContent);
    expect(items.slice(0, 2)).toEqual(["Re-analyse results", "Re-run code & experiment"]);
  });

  it("after an approved report offers a new report and links to it", async () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    experiments = [{ id: "e1", status: "approved", run_id: "run-1" }];
    render(<RunControl project={project} runs={[run({ current_stage: "report", completed_through: "report" })]} loading={false} />);
    expect(screen.getByRole("link", { name: "Read the report" })).toHaveAttribute("href", `/projects/${project.id}/report`);
    expect(screen.getByRole("button", { name: /Write a new report/ })).toBeInTheDocument();
  });

  it("points at the report tab while the report waits for the final review", () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    render(<RunControl project={project} runs={[run({ status: "waiting_approval", current_stage: "report", completed_through: "results" })]} loading={false} />);
    expect(screen.getByRole("link", { name: /ready for your final review/ })).toHaveAttribute("href", `/projects/${project.id}/report`);
  });

  it("continues with code when the design is approved but nothing has run", async () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    experiments = [{ id: "e1", status: "approved", run_id: "run-1" }];
    const user = userEvent.setup();
    render(<RunControl project={project} runs={[run({ completed_through: "experiment_design" })]} loading={false} />);
    await user.click(screen.getByRole("button", { name: /Continue: code & experiment/ }));
    expect(startMutate.mock.calls[0][0]).toBe("coding");
  });

  it("points at the experiment tab while the design waits for approval", () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    render(
      <RunControl
        project={project}
        runs={[run({ status: "waiting_approval", current_stage: "experiment_design", completed_through: "gaps" })]}
        loading={false}
      />,
    );
    expect(screen.getByRole("link", { name: /experiment design is ready/ })).toHaveAttribute("href", `/projects/${project.id}/experiment`);
  });
});
