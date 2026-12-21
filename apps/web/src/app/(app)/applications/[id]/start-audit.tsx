"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";
import type { AuditSummary } from "@/lib/types";

export function StartAuditButton({ applicationId, disabledReason }: { applicationId: string; disabledReason?: string }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState("");

  async function start() {
    if (pending) return;
    setPending(true);
    setFailure("");
    try {
      const audit = await send<AuditSummary>("POST", `/applications/${applicationId}/audits`);
      router.push(`/audits/${audit.id}`);
    } catch (error) {
      setFailure(error instanceof ApiError ? error.message : "The audit could not be started.");
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col items-start gap-2">
      <Button onClick={start} disabled={pending || Boolean(disabledReason)} aria-describedby="start-audit-note">
        {pending ? "Starting…" : "Run an audit"}
      </Button>
      <p id="start-audit-note" role="status" className="text-sm text-muted">
        {failure ? <span className="text-bad">{failure}</span> : disabledReason}
      </p>
    </div>
  );
}
