"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Form, Textarea } from "@/components/form";
import { Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";

/** Refreshes the page while the builder works or the re-audit runs. */
export function Waiting({ active, text }: { active: boolean; text: string }) {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => router.refresh(), 2500);
    return () => clearInterval(timer);
  }, [active, router]);
  return (
    <p role="status" className={active ? "text-sm text-muted" : "sr-only"}>
      {active ? text : ""}
    </p>
  );
}

export function FixForm({ cycleId, initial }: { cycleId: string; initial: string }) {
  const router = useRouter();
  return (
    <Form
      submitLabel="Send this fix to the builder"
      pendingLabel="Sending…"
      onSubmit={async (data) => {
        await send("POST", `/cycles/${cycleId}/fix`, { request: data.get("request") });
        router.refresh();
      }}
    >
      <Textarea
        label="Fix request"
        name="request"
        required
        maxLength={5000}
        rows={10}
        defaultValue={initial}
        hint="Written from the chosen findings. Edit it as you like: the builder changes only what this asks, and the result is a new version."
      />
    </Form>
  );
}

export function ReauditButton({ cycleId, label }: { cycleId: string; label: string }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState("");
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button
        disabled={pending}
        onClick={async () => {
          setPending(true);
          setFailure("");
          try {
            await send("POST", `/cycles/${cycleId}/reaudit`);
            router.refresh();
          } catch (error) {
            setFailure(error instanceof ApiError ? error.message : "That did not work. Try again.");
          } finally {
            setPending(false);
          }
        }}
      >
        {pending ? "Starting…" : label}
      </Button>
      <p role="status" className="text-sm text-bad">
        {failure}
      </p>
    </div>
  );
}
