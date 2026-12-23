import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makePlan, makeProject } from "@/__tests__/fixtures";
import type { ProjectPaper, Run, SynthesisClaim } from "@/lib/api";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const startMutate = vi.fn();
let plans: ReturnType<typeof makePlan>[] = [];
const experiments: { id: string; status: string; run_id: string }[] = [];
vi.mock("@/lib/queries", () => ({
  usePaperAbstract: () => ({ isPending: false, data: { abstract: "An abstract about fusion." } }),
  useProjectPlans: () => ({ data: plans }),
  useExperiments: () => ({ data: experiments }),
  useStartRun: () => ({ mutate: startMutate, isPending: false }),
  useCancelRun: () => ({ mutate: vi.fn(), isPending: false }),
  useCapabilities: () => ({ isPending: false, data: { agents_enabled: true, agent_model: "groq/x", kb_answers_enabled: true } }),
}));

const { PaperCard, authorLine } = await import("@/components/literature/paper-card");
const { ClaimList } = await import("@/app/(app)/projects/[id]/synthesis/synthesis-view");
const { RunControl, canContinueFromPlan } = await import("@/components/workflow/run-control");

beforeEach(() => {
  vi.clearAllMocks();
  plans = [];
});

function paper(overrides: Partial<ProjectPaper> = {}): ProjectPaper {
  return {
    paper: {
      id: "p1",
      title: "Hybrid retrieval for faithful RAG",
      authors: [{ name: "Ada Lovelace" }, { name: "Alan Turing" }, { name: "Grace Hopper" }, { name: "Edsger Dijkstra" }],
      year: 2024,
      venue: "ACL",
      doi: "10.1000/x",
      arxiv_id: null,
      url: null,
      open_access: true,
      license: null,
      citation_count: 12,
      sources: ["arxiv", "openalex"],
      metadata_verified: true,
      verification: { method: "crossref" },
      fulltext_status: "full_text",
      page_count: 9,
    },
    relevance: 0.83,
    rank: 1,
    included: true,
    inclusion_reason: "verified via crossref",
    found_by: [{ source: "arxiv", query: "hybrid retrieval" }],
    analysis: {
      id: "a1",
      status: "ok",
      methodology: "Compared retrieval pipelines.",
      findings: [
        { statement: "Fusion helps.", quote: "fusion improved faithfulness by twelve points", verified: true, evidence_id: "e1", page: 4 },
        { statement: "Always better.", quote: "hybrid is always better", verified: false, evidence_id: "e2", page: null },
      ],
      limitations: [
        { statement: "Small set.", quote: "the small evaluation set", verified: true, evidence_id: "e3", page: 7, stated_by_authors: true },
        { statement: "No latency study.", quote: "x", verified: false, evidence_id: "e4", page: null, stated_by_authors: false },
      ],
      conclusions: "Fusion is worth it.",
      relevance_note: "Directly relevant.",
      based_on: "full_text",
      model: "groq/openai/gpt-oss-120b",
      error: null,
    },
    ...overrides,
  };
}

describe("PaperCard", () => {
  it("shows verification, full-text status, sources and a DOI link", () => {
    render(<PaperCard projectId="proj" item={paper()} />);
    expect(screen.getByText(/verified via Crossref/)).toBeInTheDocument();
    expect(screen.getByText(/full text · 9 pp\./)).toBeInTheDocument();
    expect(screen.getByText("similarity 0.830")).toBeInTheDocument();
    expect(screen.getByText("OpenAlex")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open Hybrid retrieval/ })).toHaveAttribute("href", "https://doi.org/10.1000/x");
    expect(authorLine(paper().paper)).toBe("Ada Lovelace, Alan Turing, Grace Hopper et al. · 2024 · ACL");
  });

  it("expands to quotes, marking unverified quotes and inferred limitations", async () => {
    const user = userEvent.setup();
    render(<PaperCard projectId="proj" item={paper()} />);
    await user.click(screen.getByRole("button", { name: "Show analysis" }));
    expect(screen.getAllByText(/found verbatim in the paper/)).toHaveLength(2);
    expect(screen.getAllByText(/excluded from evidence/)).toHaveLength(2);
    expect(screen.getByText("stated by the authors")).toBeInTheDocument();
    expect(screen.getByText("inferred by the agent")).toBeInTheDocument();
    expect(screen.getByText("page 4")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show abstract" }));
    expect(screen.getByText("An abstract about fusion.")).toBeInTheDocument();
  });

  it("explains why a paper was excluded", () => {
    const p = paper({ included: false, analysis: null, inclusion_reason: "metadata not verified: no DOI or arXiv id to verify" });
    p.paper.metadata_verified = false;
    render(<PaperCard projectId="proj" item={p} />);
    expect(screen.getByText("unverified")).toBeInTheDocument();
    expect(screen.getByText(/Excluded: metadata not verified/)).toBeInTheDocument();
  });
});

describe("ClaimList", () => {
  const claims: SynthesisClaim[] = [
    {
      id: "c1", position: 1, text: "Fusion improves faithfulness.", claim_type: "consensus", proposed_type: "consensus",
      sub_question_ids: ["Q1"],
      evidence: [
        { id: "e1", paper_id: "p1", paper_title: "A", paper_ref: "Lovelace et al. (2024)", kind: "finding_quote", quote: "fusion improved faithfulness", page: 4, verified: true, url: "https://doi.org/10.1/a", stance: "supports" },
        { id: "e2", paper_id: "p2", paper_title: "B", paper_ref: "Turing (2023)", kind: "passage", quote: "rank fusion helps", page: null, verified: true, url: null, stance: "supports" },
      ],
    },
    {
      id: "c2", position: 2, text: "One paper reports gains.", claim_type: "finding", proposed_type: "consensus",
      sub_question_ids: [],
      evidence: [
        { id: "e1", paper_id: "p1", paper_title: "A", paper_ref: "Lovelace et al. (2024)", kind: "finding_quote", quote: "q", page: null, verified: true, url: null, stance: "supports" },
      ],
    },
  ];

  it("groups claims by type with evidence, and discloses rule reclassification", () => {
    render(<ClaimList claims={claims} />);
    const consensus = screen.getByRole("region", { name: "Consensus" });
    expect(within(consensus).getByText("2 evidence · 2 papers · Q1")).toBeInTheDocument();
    expect(within(consensus).getByText("retrieved passage")).toBeInTheDocument();
    expect(within(consensus).getByRole("link", { name: "Open A" })).toHaveAttribute("href", "https://doi.org/10.1/a");
    const finding = screen.getByRole("region", { name: "Finding" });
    expect(within(finding).getByText(/proposed as consensus, reclassified by a rule/)).toBeInTheDocument();
  });
});

describe("RunControl continuing from an approved plan", () => {
  const project = makeProject({ status: "paused" });
  const run = (o: Partial<Run> = {}): Run => ({
    id: "run-1", project_id: project.id, status: "completed", current_stage: "planning", completed_through: "planning",
    question_version: project.research_question!.version, seed: 1, config: {}, error: null, started_at: null,
    finished_at: null, created_at: new Date().toISOString(), ...o,
  });

  it("offers to continue with the literature review, or to re-plan", async () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    const user = userEvent.setup();
    render(<RunControl project={project} runs={[run()]} loading={false} />);
    await user.click(screen.getByRole("button", { name: /Continue: literature review/ }));
    expect(startMutate.mock.calls[0][0]).toBe("literature");
    await user.click(screen.getByRole("button", { name: /Redo an earlier stage/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Re-plan" }));
    expect(startMutate.mock.calls[1][0]).toBe("planning");
  });

  it("does not continue from a plan made for an older question version", () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    const old = run({ question_version: 1 });
    expect(canContinueFromPlan(project, [old], plans)).toBe(false);
    render(<RunControl project={project} runs={[old]} loading={false} />);
    expect(screen.queryByRole("button", { name: /Continue/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Start a new run/ })).toBeInTheDocument();
  });

  it("links to the synthesis once the review is complete", () => {
    plans = [makePlan({ status: "approved", run_id: "run-1" })];
    render(<RunControl project={project} runs={[run({ completed_through: "synthesis" })]} loading={false} />);
    expect(screen.getByRole("link", { name: "Read the synthesis" })).toHaveAttribute("href", `/projects/${project.id}/synthesis`);
    expect(screen.getByRole("button", { name: /Continue: gap identification/ })).toBeInTheDocument();
  });
});
