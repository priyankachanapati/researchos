"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, BookOpenText, ChartNoAxesColumn, ClipboardList, FileText, FlaskConical, GitCompareArrows, LayoutPanelLeft, Leaf, Telescope } from "lucide-react";
import { cn } from "@/lib/utils";

export function ProjectNav({ projectId, pendingGate }: { projectId: string; pendingGate?: "plan" | "gap" | "design" | "code" | "report" | null }) {
  const pathname = usePathname();
  const base = `/projects/${projectId}`;
  const items = [
    { href: base, label: "Overview", icon: LayoutPanelLeft, active: pathname === base },
    { href: `${base}/plan`, label: "Research plan", icon: ClipboardList, active: pathname.startsWith(`${base}/plan`), dot: pendingGate === "plan" },
    { href: `${base}/literature`, label: "Literature", icon: BookOpenText, active: pathname.startsWith(`${base}/literature`) },
    { href: `${base}/synthesis`, label: "Synthesis", icon: GitCompareArrows, active: pathname.startsWith(`${base}/synthesis`) },
    { href: `${base}/gaps`, label: "Gaps", icon: Telescope, active: pathname.startsWith(`${base}/gaps`), dot: pendingGate === "gap" },
    {
      href: `${base}/experiment`,
      label: "Experiment",
      icon: FlaskConical,
      active: pathname.startsWith(`${base}/experiment`),
      dot: pendingGate === "design" || pendingGate === "code",
    },
    { href: `${base}/results`, label: "Results", icon: ChartNoAxesColumn, active: pathname.startsWith(`${base}/results`) },
    { href: `${base}/report`, label: "Report", icon: FileText, active: pathname.startsWith(`${base}/report`), dot: pendingGate === "report" },
    { href: `${base}/energy`, label: "Energy", icon: Leaf, active: pathname.startsWith(`${base}/energy`) },
    { href: `${base}/monitor`, label: "Agent activity", icon: Activity, active: pathname.startsWith(`${base}/monitor`) },
  ];
  return (
    <nav aria-label="Project sections" className="-mb-px flex gap-1 overflow-x-auto border-b">
      {items.map((it) => (
        <Link
          key={it.href}
          href={it.href}
          aria-current={it.active ? "page" : undefined}
          className={cn(
            "relative inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
            it.active ? "border-primary font-medium text-foreground [box-shadow:0_10px_14px_-12px_rgb(var(--glow))]" : "border-transparent text-muted-foreground hover:text-foreground",
          )}
        >
          <it.icon className="size-4" />
          {it.label}
          {it.dot && <span className="size-1.5 rounded-full bg-warning" aria-label="approval pending" />}
        </Link>
      ))}
    </nav>
  );
}
