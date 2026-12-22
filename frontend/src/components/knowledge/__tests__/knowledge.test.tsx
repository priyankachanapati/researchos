import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AnswerView } from "@/components/knowledge/answer-view";
import { ConfidenceMeter } from "@/components/knowledge/evidence";
import { parseBlocks } from "@/components/knowledge/mini-markdown";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { KBConfidence } from "@/lib/api";

describe("parseBlocks", () => {
  it("keeps fenced code whole and recognises lists and headings", () => {
    const blocks = parseBlocks("## Title\n\nIntro text.\n\n```python\na = 1\n\nb = 2\n```\n\n- one\n- two\n\n1. first\n2. second");
    expect(blocks.map((b) => b.kind)).toEqual(["heading", "paragraph", "code", "list", "list"]);
    expect(blocks[2]).toMatchObject({ kind: "code", lang: "python", text: "a = 1\n\nb = 2" });
    expect(blocks[3]).toMatchObject({ ordered: false, items: ["one", "two"] });
    expect(blocks[4]).toMatchObject({ ordered: true, items: ["first", "second"] });
  });

  it("never renders raw HTML", () => {
    const { container } = render(
      <AnswerView answer={{ segments: [{ text: "<img src=x onerror=alert(1)> text", citations: [] }] }} onSelectPassage={() => {}} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x onerror=alert(1)>");
  });
});

describe("AnswerView", () => {
  const answer = {
    segments: [
      { text: "Seed every RNG.", citations: [{ passage_rank: 1, cited_text: "torch.manual_seed", start_char: 0, end_char: 17, verified: true }] },
      { text: " Also use deterministic algorithms.", citations: [{ passage_rank: 2, cited_text: "made up", start_char: 0, end_char: 7, verified: false }] },
      { text: " This sentence has no source.", citations: [] },
    ],
  };

  it("renders a chip per cited passage and flags unverified quotes", () => {
    render(<AnswerView answer={answer} onSelectPassage={() => {}} />);
    expect(screen.getByRole("button", { name: "Citation 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Citation 2 (could not be verified)" })).toBeInTheDocument();
  });

  it("marks uncited text as unsupported", () => {
    render(<AnswerView answer={answer} onSelectPassage={() => {}} />);
    expect(screen.getByTitle("Not supported by a citation")).toHaveTextContent("This sentence has no source.");
  });

  it("jumps to the cited passage", async () => {
    const onSelect = vi.fn();
    render(<AnswerView answer={answer} onSelectPassage={onSelect} />);
    await userEvent.click(screen.getByRole("button", { name: "Citation 1" }));
    expect(onSelect).toHaveBeenCalledWith(1);
  });

  it("places chips for citations inside code after the code block", () => {
    const { container } = render(
      <AnswerView
        answer={{ segments: [{ text: "```python\nx = 1\n```", citations: [{ passage_rank: 3, cited_text: "x = 1", start_char: 0, end_char: 5, verified: true }] }] }}
        onSelectPassage={() => {}}
      />,
    );
    expect(container.querySelector("pre")?.textContent).toBe("x = 1");
    expect(screen.getByRole("button", { name: "Citation 3" })).toBeInTheDocument();
  });
});

describe("ConfidenceMeter", () => {
  const confidence: KBConfidence = {
    method: "kb-confidence-v1",
    kind: "answer",
    score: 0.81,
    label: "high",
    components: { top_relevance: 0.92, supporting_passages: 3, support_term: 1, citation_coverage: 0.9, verified_citation_ratio: 1 },
    weights: { top_relevance: 0.6, support: 0.15, grounded_coverage: 0.25 },
    thresholds: { refuse_below: 0.31, support: 0.55, high: 0.75, medium: 0.5, calibrated: true, calibration_note: "calibrated on 77 questions" },
    below_refusal_threshold: false,
  };

  it("shows the score, label and every component of the methodology", () => {
    render(
      <TooltipProvider>
        <ConfidenceMeter confidence={confidence} />
      </TooltipProvider>,
    );
    expect(screen.getByRole("meter", { name: "Confidence" })).toHaveAttribute("aria-valuenow", "0.81");
    expect(screen.getByText("high")).toBeInTheDocument();
    expect(screen.getByText("Answer confidence")).toBeInTheDocument();
    expect(screen.getByText(/92%/)).toBeInTheDocument();
    expect(screen.getByText(/90% cited · 100% verified/)).toBeInTheDocument();
    expect(screen.getByText(/calibrated on 77 questions/)).toBeInTheDocument();
  });
});
