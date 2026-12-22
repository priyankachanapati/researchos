import {
  BookOpenText,
  ClipboardList,
  Code2,
  FileText,
  FlaskConical,
  GitCompareArrows,
  LineChart,
  SearchCode,
  type LucideIcon,
} from "lucide-react";
import type { ProjectDomain, ProjectStatus, ResearchStage } from "@/lib/api";

/** The eight agent stages, in pipeline order (ARCHITECTURE_PROPOSAL.md §3). */
export const STAGES: ReadonlyArray<{
  id: ResearchStage;
  name: string;
  agent: string;
  summary: string;
  icon: LucideIcon;
  /** Human-in-the-loop gate after this stage, if any. */
  gate?: string;
}> = [
  {
    id: "planning",
    name: "Planning",
    agent: "Research Planning Agent",
    summary: "Turns the question into objectives, sub-questions and a staged plan.",
    icon: ClipboardList,
    gate: "Approve plan",
  },
  {
    id: "literature",
    name: "Literature",
    agent: "Literature Analysis Agent",
    summary: "Finds papers and extracts methods, findings and stated limitations.",
    icon: BookOpenText,
  },
  {
    id: "synthesis",
    name: "Synthesis",
    agent: "Research Synthesis Agent",
    summary: "Compares papers into cited claims: consensus, contradictions, approaches.",
    icon: GitCompareArrows,
  },
  {
    id: "gaps",
    name: "Gap analysis",
    agent: "Gap Identification Agent",
    summary: "Proposes evidence-backed gaps, checked against counter-evidence.",
    icon: SearchCode,
    gate: "Select gap",
  },
  {
    id: "experiment_design",
    name: "Experiment design",
    agent: "Experiment Design Agent",
    summary: "Hypotheses, variables, baselines, datasets and metrics.",
    icon: FlaskConical,
    gate: "Approve design",
  },
  {
    id: "coding",
    name: "Coding",
    agent: "Coding Agent",
    summary: "Writes documented experiment code and runs it in an isolated sandbox.",
    icon: Code2,
    gate: "Approve code",
  },
  {
    id: "results",
    name: "Results",
    agent: "Results Analysis Agent",
    summary: "Analyses real outputs against baselines, with statistics and charts.",
    icon: LineChart,
  },
  {
    id: "report",
    name: "Report",
    agent: "Report Generation Agent",
    summary: "Writes the cited report and exports PDF / DOCX.",
    icon: FileText,
    gate: "Final review",
  },
];

export const STATUS_META: Record<
  ProjectStatus,
  { label: string; description: string; dot: string; badge: string }
> = {
  draft: {
    label: "Draft",
    description: "Defined but no workflow has run yet.",
    dot: "bg-muted-foreground/60",
    badge: "bg-muted text-muted-foreground",
  },
  active: {
    label: "Active",
    description: "An agent workflow is running.",
    dot: "bg-primary",
    badge: "bg-accent text-accent-foreground",
  },
  paused: {
    label: "Paused",
    description: "Work is on hold.",
    dot: "bg-warning",
    badge: "bg-warning/15 text-[color-mix(in_oklch,var(--warning),var(--foreground)_45%)]",
  },
  completed: {
    label: "Completed",
    description: "The final report was approved.",
    dot: "bg-success",
    badge: "bg-success/15 text-[color-mix(in_oklch,var(--success),var(--foreground)_40%)]",
  },
  archived: {
    label: "Archived",
    description: "Hidden from active work; can be restored.",
    dot: "bg-border",
    badge: "bg-secondary text-muted-foreground",
  },
};

export const DOMAIN_META: Record<ProjectDomain, { label: string; description: string }> = {
  ai_ml: {
    label: "AI / ML research",
    description:
      "Full pipeline: literature through experiment design, sandboxed code execution, results and report.",
  },
  general: {
    label: "Literature-only research",
    description: "Any field: planning, literature, synthesis, gap analysis and report. No code execution.",
  },
};

export function stageIndex(stage: ResearchStage | null): number {
  return stage ? STAGES.findIndex((s) => s.id === stage) : -1;
}
