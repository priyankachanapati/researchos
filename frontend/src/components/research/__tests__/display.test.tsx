import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatCards } from "@/app/(app)/dashboard/dashboard-view";
import { ActivityList } from "@/components/research/activity-list";
import { PipelineRail } from "@/components/research/pipeline-rail";
import { StatusBadge } from "@/components/research/status-badge";
import { activity, summary } from "@/__tests__/fixtures";

describe("StatusBadge", () => {
  it("shows a readable label with a description tooltip", () => {
    render(<StatusBadge status="archived" />);
    const badge = screen.getByText("Archived");
    expect(badge).toHaveAttribute("title", "Hidden from active work; can be restored.");
  });
});

describe("PipelineRail", () => {
  it("shows every stage as not started before any workflow runs", () => {
    render(<PipelineRail currentStage={null} domain="ai_ml" />);
    const items = within(screen.getByRole("list", { name: "Research pipeline" })).getAllByRole("listitem");
    expect(items).toHaveLength(8);
    expect(screen.getAllByText("Not started")).toHaveLength(8);
    expect(screen.getAllByText(/Human checkpoint:/)).toHaveLength(5);
  });

  it("marks completed and current stages from current_stage", () => {
    render(<PipelineRail currentStage="gaps" domain="ai_ml" />);
    expect(screen.getAllByText("Complete")).toHaveLength(3);
    expect(screen.getAllByText("In progress")).toHaveLength(1);
    expect(screen.getAllByText("Not started")).toHaveLength(4);
  });

  it("excludes experiment stages from literature-only projects", () => {
    render(<PipelineRail currentStage={null} domain="general" />);
    expect(screen.getAllByText("Not in this workflow")).toHaveLength(3);
  });
});

describe("ActivityList", () => {
  it("renders audit-derived descriptions, actors and project links", () => {
    render(<ActivityList entries={activity} showProject />);
    expect(screen.getByText(/Deleted project/)).toBeInTheDocument();
    expect(screen.getByText("deleted project")).toBeInTheDocument();
    expect(screen.getByText("Account sync")).toBeInTheDocument();
    expect(screen.getByText(/Changed status to archived/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Live project" })).toHaveAttribute("href", "/projects/p1");
  });
});

describe("StatCards", () => {
  it("shows the API's counts verbatim", () => {
    render(<StatCards summary={summary} />);
    expect(screen.getByTestId("stat-Research projects")).toHaveTextContent("7");
    expect(screen.getByTestId("stat-Pending approvals")).toHaveTextContent("2");
    expect(screen.getByTestId("stat-Active workflows")).toHaveTextContent("1");
    expect(screen.getByRole("link", { name: "Open pending approvals" })).toHaveAttribute("href", "/approvals");
    expect(screen.getByTestId("stat-Question revisions")).toHaveTextContent("11");
    expect(screen.getByText("2 archived")).toBeInTheDocument();
  });
});
