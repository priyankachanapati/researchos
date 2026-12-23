"use client";

import { useState } from "react";
import { Check, Loader2, MessageSquareWarning, ShieldAlert, X } from "lucide-react";
import { toast } from "sonner";
import { errorMessage } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { Approval } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useDecide } from "@/lib/queries";

const DECIDED: Record<Approval["status"], string> = {
  pending: "Waiting for your decision",
  approved: "Approved",
  rejected: "Rejected",
  revision_requested: "Revision requested",
  cancelled: "Withdrawn (run cancelled)",
};

/**
 * Generic human checkpoint (design and code gates): approve, request a revision with feedback,
 * or reject. `blocked` explains why approval is disabled; the API enforces the same rule.
 */
export function GateDecision({
  approval,
  projectId,
  what,
  blocked,
  revisePlaceholder,
}: {
  approval: Approval | null;
  projectId: string;
  what: string;
  blocked?: { rule: string; reason: string } | null;
  revisePlaceholder: string;
}) {
  const decide = useDecide(projectId);
  const [mode, setMode] = useState<"idle" | "request_revision" | "reject">("idle");
  const [feedback, setFeedback] = useState("");

  if (!approval) return <p className="text-sm text-muted-foreground">No checkpoint was opened for this version.</p>;
  if (approval.status !== "pending") {
    return (
      <div className="space-y-1 text-sm">
        <p className="font-medium">{DECIDED[approval.status]}</p>
        {approval.decided_at && (
          <p className="text-xs text-muted-foreground">
            <time dateTime={approval.decided_at} title={absoluteTime(approval.decided_at)}>
              {relativeTime(approval.decided_at)}
            </time>
          </p>
        )}
        {approval.feedback && <blockquote className="border-l-2 pl-3 text-muted-foreground">{approval.feedback}</blockquote>}
      </div>
    );
  }

  const submit = (decision: "approve" | "request_revision" | "reject") =>
    decide.mutate(
      { approvalId: approval.id, decision, feedback: decision === "approve" ? undefined : feedback },
      {
        onSuccess: () => {
          toast.success(
            decision === "approve" ? `${what} approved` : decision === "reject" ? `${what} rejected` : "Revision requested",
          );
          setMode("idle");
          setFeedback("");
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  const busy = decide.isPending;

  return (
    <div className="space-y-4">
      {blocked && (
        <div className="flex gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm">
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-destructive" />
          <p>
            <span className="font-medium">Approval is blocked by rule {blocked.rule}.</span>{" "}
            <span className="text-muted-foreground">{blocked.reason}</span>
          </p>
        </div>
      )}
      {mode === "idle" ? (
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => submit("approve")} disabled={busy || Boolean(blocked)}>
            {busy ? <Loader2 className="animate-spin" /> : <Check />} Approve {what.toLowerCase()}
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
            if (mode === "reject" || feedback.trim()) submit(mode);
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor={`gate-feedback-${approval.id}`}>
              {mode === "request_revision" ? "What should change?" : "Reason (optional)"}
            </Label>
            <Textarea
              id={`gate-feedback-${approval.id}`}
              rows={4}
              value={feedback}
              onChange={(e) => setFeedback(e.target.value.slice(0, 4000))}
              placeholder={mode === "request_revision" ? revisePlaceholder : `Why the ${what.toLowerCase()} is rejected`}
              autoFocus
            />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button
              type="submit"
              variant={mode === "reject" ? "destructive" : "default"}
              disabled={busy || (mode === "request_revision" && !feedback.trim())}
            >
              {busy && <Loader2 className="animate-spin" />}
              {mode === "reject" ? `Reject ${what.toLowerCase()}` : "Send for revision"}
            </Button>
            <Button type="button" variant="ghost" onClick={() => setMode("idle")} disabled={busy}>
              Back
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
