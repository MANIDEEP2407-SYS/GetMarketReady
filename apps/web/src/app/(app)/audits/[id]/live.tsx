"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Badge, Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";
import { formatDateTime } from "@/lib/format";
import { auditStateLabel, auditStateTone } from "@/lib/labels";
import type { AuditDetail } from "@/lib/types";

const STAGES = [
  ["queued", "Queued"],
  ["profiling", "Reading sources"],
  ["investigating", "Mapping"],
  ["interpreting", "Summarising"],
  ["security", "Security checks"],
  ["testing", "Live checks"],
  ["functional", "Journeys"],
  ["product", "Pages"],
  ["reconciling", "Reconciling"],
  ["scoring", "Scoring"],
  ["reporting", "Recording"],
] as const;
const ACTIVE = new Set(["queued", "running"]);
const POLL_MS = 1500;

/** Live state of an audit. Polls while it runs, then refreshes the page to show results. */
export function AuditLive({ initial, canCancel }: { initial: AuditDetail; canCancel: boolean }) {
  const router = useRouter();
  const [audit, setAudit] = useState(initial);
  const [failure, setFailure] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const log = useRef<HTMLOListElement>(null);
  const active = ACTIVE.has(audit.state);

  useEffect(() => {
    if (!active) return;
    let stopped = false;
    const timer = setInterval(async () => {
      try {
        const response = await fetch(`/api/v1/audits/${audit.id}`, { cache: "no-store" });
        if (!response.ok || stopped) return;
        const next: AuditDetail = await response.json();
        setAudit(next);
        if (!ACTIVE.has(next.state)) router.refresh();
      } catch {
        // A missed poll is retried on the next tick.
      }
    }, POLL_MS);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [active, audit.id, router]);

  // Keep the newest entry in view inside the log, without scrolling the page.
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [audit.progress.length]);

  async function cancel() {
    setCancelling(true);
    try {
      setAudit({ ...audit, ...(await send<AuditDetail>("POST", `/audits/${audit.id}/cancel`)), cancel_requested: true });
      router.refresh();
    } catch (error) {
      setFailure(error instanceof ApiError ? error.message : "The audit could not be cancelled.");
    } finally {
      setCancelling(false);
    }
  }

  const stage = audit.state === "queued" ? "queued" : audit.stage;
  const current = STAGES.findIndex(([id]) => id === stage);
  const latest = audit.progress.at(-1);

  return (
    <section aria-labelledby="progress-heading" className="rounded-lg border border-line bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="progress-heading" className="flex items-center gap-2 text-base font-semibold">
          Progress <Badge tone={auditStateTone[audit.state]}>{auditStateLabel[audit.state]}</Badge>
        </h2>
        {active && canCancel && (
          <Button variant="secondary" onClick={cancel} disabled={cancelling || audit.cancel_requested}>
            {audit.cancel_requested ? "Cancelling…" : "Cancel audit"}
          </Button>
        )}
      </div>

      {active && (
        <ol className="mt-4 grid gap-2 sm:grid-cols-5" aria-label="Stages">
          {STAGES.map(([id, label], index) => {
            const state = index < current ? "done" : index === current ? "current" : "waiting";
            return (
              <li
                key={id}
                aria-current={state === "current" ? "step" : undefined}
                className={
                  state === "current"
                    ? "rounded border border-accent px-3 py-2 text-sm text-ink"
                    : state === "done"
                      ? "rounded border border-line px-3 py-2 text-sm text-muted line-through decoration-muted/60"
                      : "rounded border border-dashed border-line px-3 py-2 text-sm text-muted"
                }
              >
                {label}
              </li>
            );
          })}
        </ol>
      )}

      {/* Announces each new step politely, without moving focus. */}
      <p role="status" className="sr-only">
        {latest ? latest.message : ""}
      </p>

      {audit.progress.length > 0 ? (
        <ol
          ref={log}
          tabIndex={0}
          aria-label="Progress log"
          className="mt-4 max-h-72 space-y-1 overflow-y-auto rounded border border-line bg-ground p-3 font-mono text-xs"
        >
          {audit.progress.map((entry) => (
            <li
              key={entry.id}
              className={entry.level === "error" ? "text-bad" : entry.level === "warn" ? "text-warn" : "text-ink"}
            >
              <time className="text-muted" dateTime={entry.at}>
                {formatDateTime(entry.at).slice(-9, -4)}
              </time>{" "}
              {entry.message}
            </li>
          ))}
        </ol>
      ) : (
        <p className="mt-4 text-sm text-muted">
          Waiting for a worker to pick this audit up. If nothing happens, check that the worker process is running.
        </p>
      )}
      {audit.error && <p className="mt-3 text-sm text-bad">{audit.error}</p>}
      {failure && (
        <p className="mt-3 text-sm text-bad" role="alert">
          {failure}
        </p>
      )}
    </section>
  );
}
