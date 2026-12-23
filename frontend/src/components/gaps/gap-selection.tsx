"use client";

import { useState } from "react";
import { Check, Loader2, MessageSquareWarning, X } from "lucide-react";
import { toast } from "sonner";
import { errorMessage } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Textarea } from "@/components/ui/textarea";
import type { GapSetDetail } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useDecide } from "@/lib/queries";
import { GapTypeBadge } from "./gap-card";

const MAX_FEEDBACK = 4000;

/**
 * The gap-selection checkpoint. Approving requires choosing exactly one gap; the API enforces
 * the same rule (GAPSEL-001).
 */
export function GapSelection({ detail }: { detail: GapSetDetail }) {
  const { gap_set: set, gaps, approval } = detail;
  const decide = useDecide(set.project_id);
  const [choice, setChoice] = useState<string>("");
  const [mode, setMode] = useState<"select" | "request_revision" | "reject">("select");
  const [feedback, setFeedback] = useState("");

  if (!approval || approval.status !== "pending") {
    const chosen = gaps.find((g) => g.id === set.selected_gap_id);
    return (
      <div className="space-y-2 text-sm">
        <p className="font-medium">
          {set.status === "selected"
            ? "Gap selected"
            : set.status === "superseded"
              ? "Replaced by a revised gap set"
              : set.status === "rejected"
                ? "Gaps rejected"
                : "No decision is pending"}
        </p>
        {chosen && (
          <p className="text-muted-foreground">
            G{chosen.position}: {chosen.title}
          </p>
        )}
        {approval?.decided_at && (
          <p className="text-xs text-muted-foreground">
            <time dateTime={approval.decided_at} title={absoluteTime(approval.decided_at)}>
              {relativeTime(approval.decided_at)}
            </time>
          </p>
        )}
        {approval?.feedback && <blockquote className="border-l-2 pl-3 text-muted-foreground">{approval.feedback}</blockquote>}
      </div>
    );
  }

  const submit = (decision: "approve" | "request_revision" | "reject") =>
    decide.mutate(
      {
        approvalId: approval.id,
        decision,
        feedback: decision === "approve" ? undefined : feedback,
        selectedGapId: decision === "approve" ? choice : undefined,
      },
      {
        onSuccess: () => {
          toast.success(
            decision === "approve"
              ? "Gap selected"
              : decision === "reject"
                ? "Gaps rejected and run closed"
                : "Revision requested: the gap agent is redrafting",
          );
          setMode("select");
          setFeedback("");
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  const busy = decide.isPending;

  if (mode !== "select") {
    const needsFeedback = mode === "request_revision";
    return (
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (!needsFeedback || feedback.trim()) submit(mode);
        }}
      >
        <div className="space-y-1.5">
          <Label htmlFor="gap-feedback">{needsFeedback ? "What should the gap agent change?" : "Reason (optional)"}</Label>
          <Textarea
            id="gap-feedback"
            rows={4}
            value={feedback}
            onChange={(e) => setFeedback(e.target.value.slice(0, MAX_FEEDBACK))}
            placeholder={needsFeedback ? "e.g. Focus on gaps an API-documentation experiment could test." : "Why these gaps are rejected"}
            autoFocus
          />
        </div>
        {!needsFeedback && (
          <p className="text-xs text-muted-foreground">Rejecting closes this run. The literature review and synthesis are kept.</p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant={needsFeedback ? "default" : "destructive"} disabled={busy || (needsFeedback && !feedback.trim())}>
            {busy && <Loader2 className="animate-spin" />}
            {needsFeedback ? "Send for revision" : "Reject gaps"}
          </Button>
          <Button type="button" variant="ghost" onClick={() => setMode("select")} disabled={busy}>
            Back
          </Button>
        </div>
      </form>
    );
  }

  return (
    <div className="space-y-4">
      <RadioGroup value={choice} onValueChange={setChoice} aria-label="Choose a research gap" className="gap-2">
        {gaps.map((g) => (
          <Label
            key={g.id}
            htmlFor={`gap-${g.id}`}
            className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 font-normal has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/5"
          >
            <RadioGroupItem id={`gap-${g.id}`} value={g.id} className="mt-0.5" />
            <span className="space-y-1">
              <span className="block text-sm leading-snug font-medium">
                G{g.position}: {g.title}
              </span>
              <GapTypeBadge type={g.gap_type} />
            </span>
          </Label>
        ))}
      </RadioGroup>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => submit("approve")} disabled={busy || !choice}>
          {busy ? <Loader2 className="animate-spin" /> : <Check />} Select this gap
        </Button>
        <Button variant="outline" onClick={() => setMode("request_revision")} disabled={busy}>
          <MessageSquareWarning /> Request different gaps
        </Button>
        <Button variant="ghost" className="text-destructive hover:text-destructive" onClick={() => setMode("reject")} disabled={busy}>
          <X /> Reject
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">The selected gap becomes the target of the experiment design (Phase 6).</p>
    </div>
  );
}
