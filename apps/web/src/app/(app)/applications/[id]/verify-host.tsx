"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Badge, Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";
import { formatDateTime } from "@/lib/format";
import type { Verification } from "@/lib/types";

function useAction() {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState("");
  async function run(action: () => Promise<unknown>) {
    if (pending) return;
    setPending(true);
    setFailure("");
    try {
      await action();
      router.refresh();
    } catch (error) {
      setFailure(error instanceof ApiError ? error.message : "That did not work. Try again.");
    } finally {
      setPending(false);
    }
  }
  return { pending, failure, run };
}

export function VerifyHost({
  applicationId,
  host,
  verification,
}: {
  applicationId: string;
  host: string;
  verification?: Verification;
}) {
  const { pending, failure, run } = useAction();
  const status = `verify-status-${host}`;

  if (!verification) {
    return (
      <div className="flex flex-col items-start gap-2">
        <p className="text-sm text-muted">
          Prove you control <span className="font-medium text-ink">{host}</span> before any live check runs.
        </p>
        <Button
          variant="secondary"
          disabled={pending}
          aria-describedby={status}
          onClick={() =>
            run(() => send("POST", `/applications/${applicationId}/verifications`, { target_host: host }))
          }
        >
          {pending ? "Creating…" : `Get a verification file for ${host}`}
        </Button>
        <p id={status} role="status" className="text-sm text-bad">
          {failure}
        </p>
      </div>
    );
  }

  const url = `https://${host}${verification.path}`;
  return (
    <div className="space-y-3">
      <p className="flex flex-wrap items-center gap-2 text-sm font-medium wrap-anywhere">
        <Badge tone={verification.verified_at ? "good" : "warn"}>
          {verification.verified_at ? "Control proven" : "Not proven yet"}
        </Badge>
        {host}
      </p>
      <p className="text-sm text-muted">
        Serve this line as plain text at <span className="font-mono text-ink wrap-anywhere">{url}</span>. Keep it
        there: every audit checks it again before testing, and removing it stops testing.
      </p>
      <pre className="overflow-x-auto rounded-md border border-line bg-ground p-3 text-sm" tabIndex={0}>
        <code>{verification.line}</code>
      </pre>
      <div className="flex flex-wrap items-center gap-3">
        <Button
          variant="secondary"
          disabled={pending}
          aria-describedby={status}
          onClick={() =>
            run(() => send("POST", `/applications/${applicationId}/verifications/${verification.id}/check`))
          }
        >
          {pending ? "Checking…" : "Check now"}
        </Button>
        <p id={status} role="status" className="text-sm text-muted">
          {failure ? (
            <span className="text-bad">{failure}</span>
          ) : verification.last_error ? (
            <span className="text-bad">Last check failed: {verification.last_error}.</span>
          ) : verification.verified_at ? (
            `Proven ${formatDateTime(verification.verified_at)}.`
          ) : (
            "Not checked yet."
          )}
        </p>
      </div>
    </div>
  );
}
