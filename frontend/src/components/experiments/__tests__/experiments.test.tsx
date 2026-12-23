import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeApproval } from "@/__tests__/fixtures";
import type { CodeDetail, Execution, ExperimentDesign } from "@/lib/api";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
const decideMutate = vi.fn();
vi.mock("@/lib/queries", () => ({ useDecide: () => ({ mutate: decideMutate, isPending: false }) }));

const { DesignView } = await import("@/components/experiments/design-view");
const { CodeView } = await import("@/components/experiments/code-view");
const { ExecutionCard } = await import("@/components/experiments/execution-card");
const { GateDecision } = await import("@/components/workflow/gate-decision");

beforeEach(() => vi.clearAllMocks());

const design: ExperimentDesign = {
  title: "Dense vs RRF retrieval on API docs",
  objective: "Measure retrieval quality as a proxy for faithfulness.",
  hypotheses: [{ id: "H1", h0: "No difference", h1: "RRF improves MRR@10", independent_variable: "retriever", dependent_variable: "ranking quality" }],
  independent_variables: [{ name: "retriever", description: "method", levels: ["dense", "bm25", "rrf"] }],
  dependent_variables: [{ name: "ranking quality", metric: "mrr_at_10" }],
  control: { name: "dense_only", description: "dense embeddings" },
  treatments: [{ name: "rrf", description: "fusion" }],
  baselines: ["dense retrieval"],
  datasets: [{ dataset_id: "researchos-kb-retrieval", usage: "chunks and labelled questions" }],
  metrics: [{ name: "mrr_at_10", definition: "mean reciprocal rank of the first gold chunk", higher_is_better: true }],
  methodology: ["build BM25", "fuse rankings"],
  statistical_test: "Wilcoxon signed-rank, alpha 0.05",
  budget: { max_minutes: 5, seeds: [1, 2, 3] },
  threats_to_validity: ["small question set"],
  limitations_vs_gap: "Retrieval quality is a proxy; claim-level faithfulness needs an LLM.",
};

const full: Execution = {
  id: "x2", code_id: "c1", kind: "full", attempt: 1, status: "succeeded", exit_code: 0, stdout_tail: "done", stderr_tail: "",
  results: { conditions: [{ name: "dense_only", seed: 1, metrics: { mrr_at_10: 0.71234 } }, { name: "rrf", seed: 1, metrics: { mrr_at_10: 0.7891 } }] },
  problems: [], sandbox_id: "sbx", provider: "e2b", duration_ms: 42100, timeout_s: 300, created_at: new Date().toISOString(),
};

describe("DesignView", () => {
  it("shows conditions, metrics, data, budget and the honest limitation", () => {
    render(<DesignView design={design} />);
    expect(screen.getByText("H1: RRF improves MRR@10")).toBeInTheDocument();
    expect(screen.getByText("dense_only")).toBeInTheDocument();
    expect(screen.getByText("researchos-kb-retrieval")).toBeInTheDocument();
    expect(screen.getByText(/≤ 5 min · seeds 1, 2, 3 · Wilcoxon/)).toBeInTheDocument();
    expect(screen.getByText(/claim-level faithfulness needs an LLM/)).toBeInTheDocument();
  });
});

describe("ExecutionCard", () => {
  it("renders the validated results table and sandbox facts", () => {
    render(<ExecutionCard execution={full} />);
    expect(screen.getByText("Succeeded")).toBeInTheDocument();
    expect(screen.getByText(/42\.1 s of 300 s limit · E2B sandbox, network off · exit 0/)).toBeInTheDocument();
    const row = screen.getByText("rrf").closest("tr") as HTMLElement;
    expect(within(row).getByText("0.7891")).toBeInTheDocument();
  });

  it("explains failures", () => {
    render(<ExecutionCard execution={{ ...full, status: "timeout", results: null, problems: ["the run exceeded its time limit"] }} />);
    expect(screen.getByText("Timed out")).toBeInTheDocument();
    expect(screen.getByText("the run exceeded its time limit")).toBeInTheDocument();
  });
});

describe("CodeView", () => {
  const detail: CodeDetail = {
    code: {
      id: "c1", experiment_id: "e1", version: 1, status: "pending_approval", entrypoint: "main.py", notes: "Implements BM25 and RRF.",
      files: [{ path: "main.py", content: "print('main')" }, { path: "bm25.py", content: "def score(): ..." }],
      kb_citations: [
        { used_for: "TfidfVectorizer", quote: "Convert a collection of raw documents", verified: true, source: "scikit-learn 1.8", url: "https://scikit-learn.org", section: "TF-IDF" },
        { used_for: "argsort", quote: "made up", verified: false, source: null, url: null, section: null },
      ],
      attempts: [{ attempt: 1, problems: ["CODE-002 No forbidden operations: import requests"], smoke: "not run" }, { attempt: 2, problems: [], smoke: "succeeded" }],
      ready: true, revision_feedback: null, model: "groq/x", created_at: new Date().toISOString(),
    },
    evaluations: [],
    approval: null,
    executions: [{ ...full, id: "x1", kind: "smoke", timeout_s: 180 }],
  };

  it("shows files, verified and unverified citations, attempts and the smoke run", async () => {
    const user = userEvent.setup();
    render(<CodeView detail={detail} />);
    expect(screen.getByText("print('main')")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "bm25.py" }));
    expect(screen.getByText("def score(): ...")).toBeInTheDocument();
    expect(screen.getByText("Documentation citations (1 verified of 2)")).toBeInTheDocument();
    expect(screen.getByText("not found in the documentation")).toBeInTheDocument();
    expect(screen.getByText(/Attempt 1: 1 problem\(s\) · smoke run not run/)).toBeInTheDocument();
    expect(screen.getByText("Smoke run")).toBeInTheDocument();
  });
});

describe("GateDecision", () => {
  it("blocks approval with the rule and still allows a revision", async () => {
    const user = userEvent.setup();
    const approval = makeApproval({ id: "ap-code", gate: "code" });
    render(<GateDecision approval={approval} projectId="p" what="Code" blocked={{ rule: "CODEGATE-001", reason: "Smoke run failed." }} revisePlaceholder="x" />);
    expect(screen.getByRole("button", { name: /Approve code/ })).toBeDisabled();
    expect(screen.getByText(/blocked by rule CODEGATE-001/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Request changes/ }));
    await user.type(screen.getByLabelText("What should change?"), "Handle empty results");
    await user.click(screen.getByRole("button", { name: "Send for revision" }));
    expect(decideMutate.mock.calls[0][0]).toEqual({ approvalId: "ap-code", decision: "request_revision", feedback: "Handle empty results" });
  });
});
