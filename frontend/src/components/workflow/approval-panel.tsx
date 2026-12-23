"use client";

import { useState } from "react";
import { Check, Loader2, MessageSquareWarning, ShieldAlert, X } from "lucide-react";
import { toast } from "sonner";
import { errorMessage } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { Approval, ApprovalDecision, Plan } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useDecide } from "@/lib/queries";

const DECIDED_COPY: Record<Approval["status"], string> = {
  pending: "Waiting for your decision",
  approved: "Approved",
  rejected: "Rejected",
  revision_requested: "Revision requested",
  cancelled: "Withdrawn (run cancelled)",
};

const MAX_FEEDBACK = 4000;

/**
 * The human checkpoint for a plan. Approval is blocked in the UI when a blocking rule
 * fails; the API enforces the same rule (APPROVAL-001) independently.
 */
export function ApprovalPanel({ plan, approval }: { plan: Plan; approval: Approval | null }) {
  const decide = useDecide(plan.project_id);
  const [mode, setMode] = useState<"idle" | "request_revision" | "reject">("idle");
  const [feedback, setFeedback] = useState("");

  if (!approval) {
    return (
      <p className="text-sm text-muted-foreground">
        {plan.author_type === "user"
          ? "This version was edited by you and approved directly."
          : "No checkpoint was opened for this version."}
      </p>
    );
  }

  if (approval.status !== "pending") {
    return (
      <div className="space-y-2 text-sm">
        <p className="font-medium">{DECIDED_COPY[approval.status]}</p>
        {approval.decided_at && (
          <p className="text-xs text-muted-foreground">
            <time dateTime={approval.decided_at} title={absoluteTime(approval.decided_at)}>
              {relativeTime(approval.decided_at)}
            </time>
          </p>
        )}
        {approval.feedback && (
          <blockquote className="border-l-2 pl-3 text-sm whitespace-pre-line text-muted-foreground">{approval.feedback}</blockquote>
        )}
      </div>
    );
  }

  const isChange = approval.gate === "plan_change";
  const submit = (decision: ApprovalDecision) =>
    decide.mutate(
      { approvalId: approval.id, decision, feedback: decision === "approve" ? undefined : feedback },
      {
        onSuccess: () => {
          toast.success(
            decision === "approve"
              ? isChange
                ? "Plan change approved: repeating the literature review"
                : "Plan approved"
              : decision === "reject"
                ? isChange
                  ? "Plan change declined: continuing with the current plan"
                  : "Plan rejected and run closed"
                : "Revision requested: the planning agent is redrafting",
          );
          setMode("idle");
          setFeedback("");
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );

  const busy = decide.isPending;
  const feedbackMissing = mode === "request_revision" && feedback.trim().length === 0;

  return (
    <div className="space-y-4">
      {isChange && (
        <div className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm">
          <p className="font-medium">The research controller proposes this plan change</p>
          <p className="mt-1 text-muted-foreground">
            Approving it repeats the literature review with this plan; declining keeps the current plan and continues to gap
            identification.
          </p>
          {approval.summary.reasons && approval.summary.reasons.length > 0 && (
            <ul className="mt-2 list-disc space-y-1 pl-4">
              {approval.summary.reasons.map((r, i) => (
                <li key={i}>{r}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {!plan.rules_passed && (
        <div className="flex gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm">
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-destructive" />
          <p>
            <span className="font-medium">Approval is blocked by rule APPROVAL-001.</span>{" "}
            <span className="text-muted-foreground">
              A blocking rule failed on this plan. Request a revision describing what to fix, or reject it.
            </span>
          </p>
        </div>
      )}

      {mode === "idle" ? (
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => submit("approve")} disabled={busy || !plan.rules_passed}>
            {busy ? <Loader2 className="animate-spin" /> : <Check />} Approve plan
          </Button>
          <Button variant="outline" onClick={() => setMode("request_revision")} disabled={busy}>
            <MessageSquareWarning /> Request changes
          </Button>
          <Button variant="ghost" className="text-destructive hover:text-destructive" onClick={() => setMode("reject")} disabled={busy}>
            <X /> Reject
          </Button>
        </div>
      ) : (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!feedbackMissing) submit(mode);
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="approval-feedback">
              {mode === "request_revision" ? "What should the planning agent change?" : "Reason (optional)"}
            </Label>
            <Textarea
              id="approval-feedback"
              value={feedback}
              onChange={(e) => setFeedback(e.target.value.slice(0, MAX_FEEDBACK))}
              rows={4}
              placeholder={
                mode === "request_revision"
                  ? "e.g. Narrow the scope to open-source embedding models and add a latency objective."
                  : "Why this plan is being rejected"
              }
              autoFocus
            />
            <p className="text-right text-[0.7rem] text-muted-foreground tabular">
              {feedback.length}/{MAX_FEEDBACK}
            </p>
          </div>
          {mode === "reject" && (
            <p className="text-xs text-muted-foreground">
              Rejecting closes this run. The plan and its history are kept, and you can start a new run later.
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant={mode === "reject" ? "destructive" : "default"} disabled={busy || feedbackMissing}>
              {busy && <Loader2 className="animate-spin" />}
              {mode === "reject" ? "Reject plan" : "Send for revision"}
            </Button>
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                setMode("idle");
                setFeedback("");
              }}
              disabled={busy}
            >
              Back
            </Button>
          </div>
        </form>
      )}
      <p className="text-xs text-muted-foreground">
        Editing a plan before approving is available through the API (<code className="font-mono">edited_plan</code>);
        an in-app editor is planned.
      </p>
    </div>
  );
}
