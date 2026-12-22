"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";
import { decisionLabel } from "@/lib/labels";
import type { FeatureAssessment } from "@/lib/types";

const CHOICES = ["keep", "remove", "unsure"] as const;

/** Records a person's decision about a feature. It changes nothing in the application. */
export function FeatureDecision({
  auditId,
  feature,
  canEdit,
}: {
  auditId: string;
  feature: FeatureAssessment;
  canEdit: boolean;
}) {
  const router = useRouter();
  const [pending, setPending] = useState<string | null>(null);
  const [failure, setFailure] = useState("");
  const decided = feature.decision ? `You decided: ${decisionLabel[feature.decision]}.` : "Not decided yet.";

  if (!canEdit) return <p className="mt-3 text-sm text-muted">{decided}</p>;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2" role="group" aria-label={`Decision for ${feature.feature}`}>
      {CHOICES.map((choice) => (
        <Button
          key={choice}
          variant={feature.decision === choice ? "primary" : "secondary"}
          aria-pressed={feature.decision === choice}
          disabled={pending !== null}
          onClick={async () => {
            setPending(choice);
            setFailure("");
            try {
              await send("POST", `/audits/${auditId}/features/${feature.id}/decision`, { decision: choice });
              router.refresh();
            } catch (error) {
              setFailure(error instanceof ApiError ? error.message : "That did not work. Try again.");
            } finally {
              setPending(null);
            }
          }}
        >
          {pending === choice ? "Saving…" : decisionLabel[choice]}
        </Button>
      ))}
      <span role="status" className="text-sm text-muted">
        {failure ? <span className="text-bad">{failure}</span> : decided}
      </span>
    </div>
  );
}
