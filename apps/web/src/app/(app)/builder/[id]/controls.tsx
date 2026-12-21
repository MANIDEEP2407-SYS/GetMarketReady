"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Form, Select, Textarea } from "@/components/form";
import { Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";
import type { BuilderState } from "@/lib/types";

const ACTIVE: BuilderState[] = ["planning", "generating", "changing"];

/** Refreshes the page while a step runs, and says what is happening. */
export function StepStatus({ state }: { state: BuilderState }) {
  const router = useRouter();
  const active = ACTIVE.includes(state);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => router.refresh(), 2000);
    return () => clearInterval(timer);
  }, [active, router]);
  const text = {
    planning: "The model is planning the app. This page updates by itself.",
    generating: "The model is writing the code from the approved plan. This page updates by itself.",
    changing: "The model is making the change you asked for. This page updates by itself.",
  }[state as "planning" | "generating" | "changing"];
  return (
    <p role="status" className={active ? "text-sm text-muted" : "sr-only"}>
      {active ? text : ""}
    </p>
  );
}

/** One request, with its own pending and failure state. */
function useAction() {
  const router = useRouter();
  const [pending, setPending] = useState<string | null>(null);
  const [failure, setFailure] = useState("");
  async function run(name: string, method: "POST" | "DELETE", path: string, body?: unknown, then?: (r: unknown) => void) {
    setPending(name);
    setFailure("");
    try {
      const result = await send<unknown>(method, path, body);
      if (then) then(result);
      else router.refresh();
    } catch (error) {
      setFailure(error instanceof ApiError ? error.message : "That did not work. Try again.");
    } finally {
      setPending(null);
    }
  }
  return { pending, failure, run };
}

export function PlanActions({ projectId, canReplan }: { projectId: string; canReplan: boolean }) {
  const { pending, failure, run } = useAction();
  const router = useRouter();
  return (
    <div className="mt-5 space-y-4 border-t border-line pt-5">
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={pending !== null} onClick={() => run("approve", "POST", `/builder/projects/${projectId}/approve`)}>
          {pending === "approve" ? "Approving…" : "Approve plan and write the code"}
        </Button>
        <p role="status" className="text-sm text-bad">
          {failure}
        </p>
      </div>
      {canReplan && (
        <details>
          <summary className="cursor-pointer text-sm text-accent">Plan again with feedback</summary>
          <Form
            className="mt-3 max-w-2xl"
            submitLabel="Plan again"
            pendingLabel="Starting…"
            onSubmit={async (data) => {
              await send("POST", `/builder/projects/${projectId}/plan`, { feedback: data.get("feedback") });
              router.refresh();
            }}
          >
            <Textarea label="What should change in the plan?" name="feedback" maxLength={2000} rows={3} />
          </Form>
        </details>
      )}
    </div>
  );
}

export function ChangeForm({ projectId, versions }: { projectId: string; versions: number[] }) {
  const router = useRouter();
  const latest = versions[versions.length - 1];
  return (
    <Form
      className="max-w-2xl"
      submitLabel="Ask for this change"
      pendingLabel="Sending…"
      onSubmit={async (data, form) => {
        await send("POST", `/builder/projects/${projectId}/changes`, {
          request: data.get("request"),
          from_version: Number(data.get("from_version")),
        });
        form.reset();
        router.refresh();
      }}
    >
      <Textarea
        label="Change"
        name="request"
        required
        maxLength={5000}
        rows={4}
        hint="One change at a time works best, for example: add a delete button to each note."
      />
      <Select label="Start from" name="from_version" defaultValue={String(latest)}>
        {[...versions].reverse().map((n) => (
          <option key={n} value={n}>
            Version {n}
            {n === latest ? " (latest)" : ""}
          </option>
        ))}
      </Select>
    </Form>
  );
}

export function VersionActions({
  projectId,
  number,
  canRestore,
  canAudit,
}: {
  projectId: string;
  number: number;
  canRestore: boolean;
  canAudit: boolean;
}) {
  const { pending, failure, run } = useAction();
  const router = useRouter();
  const base = `/builder/projects/${projectId}/versions/${number}`;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {canAudit && (
        <Button
          variant="secondary"
          disabled={pending !== null}
          onClick={() =>
            run("audit", "POST", `${base}/audit`, undefined, (r) =>
              router.push(`/audits/${(r as { audit_id: string }).audit_id}`),
            )
          }
        >
          {pending === "audit" ? "Starting…" : `Audit version ${number}`}
        </Button>
      )}
      {canRestore && (
        <Button variant="quiet" disabled={pending !== null} onClick={() => run("restore", "POST", `${base}/restore`)}>
          {pending === "restore" ? "Restoring…" : `Restore version ${number}`}
        </Button>
      )}
      <a href={`/api/v1${base}/archive`} className="text-sm text-accent underline underline-offset-4">
        Download version {number}
      </a>
      <p role="status" className="text-sm text-bad">
        {failure}
      </p>
    </div>
  );
}
