"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Badge, Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";
import { severityTone, verificationLabel } from "@/lib/labels";
import type { Cycle, Finding } from "@/lib/types";

export function ChooseFindings({
  applicationId,
  auditId,
  findings,
}: {
  applicationId: string;
  auditId: string;
  findings: Finding[];
}) {
  const router = useRouter();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState("");

  if (!findings.length) return <p className="text-sm text-muted">This audit has no findings to fix.</p>;

  async function start() {
    setPending(true);
    setFailure("");
    try {
      const cycle = await send<Cycle>("POST", `/applications/${applicationId}/cycles`, {
        audit_id: auditId,
        finding_ids: [...chosen],
      });
      router.push(`/cycles/${cycle.id}`);
    } catch (error) {
      setFailure(error instanceof ApiError ? error.message : "That did not work. Try again.");
      setPending(false);
    }
  }

  return (
    <div className="space-y-4">
      <fieldset>
        <legend className="sr-only">Findings to fix</legend>
        <ul className="divide-y divide-line">
          {findings.map((f) => {
            const opinion = f.basis === "model_opinion";
            const id = `finding-${f.id}`;
            return (
              <li key={f.id} className="flex gap-3 py-3">
                <input
                  id={id}
                  type="checkbox"
                  className="mt-1 size-5 shrink-0 accent-current"
                  disabled={opinion}
                  checked={chosen.has(f.id)}
                  aria-describedby={`${id}-detail`}
                  onChange={(event) => {
                    const next = new Set(chosen);
                    if (event.target.checked) next.add(f.id);
                    else next.delete(f.id);
                    setChosen(next);
                  }}
                />
                <div className="min-w-0">
                  <label htmlFor={id} className="font-medium">
                    {f.title}
                  </label>
                  <p id={`${id}-detail`} className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted">
                    <Badge tone={severityTone[f.severity]}>{f.severity}</Badge>
                    <Badge>{verificationLabel[f.verification]}</Badge>
                    {f.subject && <span className="wrap-anywhere">{f.subject}</span>}
                    {opinion && <span>A language model&apos;s opinion: cannot be re-checked.</span>}
                  </p>
                </div>
              </li>
            );
          })}
        </ul>
      </fieldset>
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={!chosen.size || pending} onClick={start}>
          {pending ? "Starting…" : `Start a cycle with ${chosen.size} ${chosen.size === 1 ? "finding" : "findings"}`}
        </Button>
        <p role="status" className="text-sm text-bad">
          {failure}
        </p>
      </div>
    </div>
  );
}
