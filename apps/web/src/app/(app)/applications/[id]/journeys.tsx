"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmButton } from "@/components/confirm";
import { Form, Input, Select, Textarea } from "@/components/form";
import { Badge, Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";
import type { Application, Journey } from "@/lib/types";

const example = `go to /login
fill "Email" with "tester@example.com"
fill "Password" with "a-test-password"
click "Sign in"
expect text "Welcome back"`;

const grammar = [
  ["go to /path", "open a page on the tested host"],
  ['click "Name"', "a button or link by its visible name; click link \"…\" for links only"],
  ['fill "Label" with "value"', "type into a field found by its label"],
  ['select "Option" in "Label"', "choose from a drop-down"],
  ['check "Label"', "tick a checkbox"],
  ['press "Enter"', "press a key"],
  ['expect text "…"', "also: expect no text, expect url contains, expect title contains"],
];

function JourneyForm({
  app,
  journey,
  onDone,
}: {
  app: Application;
  journey?: Journey;
  onDone: () => void;
}) {
  const router = useRouter();
  const requirements = app.requirements.filter((r) => r.kind !== "external_service");
  return (
    <Form
      submitLabel={journey ? "Save journey" : "Add journey"}
      pendingLabel="Saving…"
      onSubmit={async (data, form) => {
        const body = {
          name: data.get("name"),
          script: data.get("script"),
          requirement_id: data.get("requirement_id") || null,
        };
        const base = `/applications/${app.id}/journeys`;
        await send(journey ? "PUT" : "POST", journey ? `${base}/${journey.id}` : base, body);
        form.reset();
        onDone();
        router.refresh();
      }}
      actions={
        <Button type="button" variant="secondary" onClick={onDone}>
          Cancel
        </Button>
      }
    >
      <Input label="Name" name="name" required maxLength={120} defaultValue={journey?.name} />
      <Select
        label="Checks requirement"
        name="requirement_id"
        defaultValue={journey?.requirement_id ?? ""}
        hint="Linking a journey is how a requirement gets tested. A requirement with no journey is reported as not tested."
      >
        <option value="">None</option>
        {requirements.map((r) => (
          <option key={r.id} value={r.id}>
            {r.text}
          </option>
        ))}
      </Select>
      <Textarea
        label="Steps"
        name="script"
        required
        rows={7}
        maxLength={5000}
        spellCheck={false}
        className="font-mono text-sm"
        defaultValue={journey?.script ?? example}
        hint="One step per line. Use test accounts and made-up data only: the browser really submits what you write."
      />
      <details className="text-sm text-muted">
        <summary className="cursor-pointer text-ink">Step reference</summary>
        <dl className="mt-2 grid gap-x-4 gap-y-1 sm:grid-cols-[max-content_1fr]">
          {grammar.map(([step, meaning]) => (
            <div key={step} className="contents">
              <dt className="font-mono text-ink">{step}</dt>
              <dd>{meaning}</dd>
            </div>
          ))}
        </dl>
      </details>
    </Form>
  );
}

function Approve({ app, journey }: { app: Application; journey: Journey }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState("");
  return (
    <span className="flex items-center gap-2">
      <Button
        variant="secondary"
        disabled={pending}
        aria-label={`Approve ${journey.name}`}
        onClick={async () => {
          setPending(true);
          setFailure("");
          try {
            await send("POST", `/applications/${app.id}/journeys/${journey.id}/approve`);
            router.refresh();
          } catch (error) {
            setFailure(error instanceof ApiError ? error.message : "That did not work. Try again.");
          } finally {
            setPending(false);
          }
        }}
      >
        {pending ? "Approving…" : "Approve"}
      </Button>
      <span role="status" className="text-sm text-bad">
        {failure}
      </span>
    </span>
  );
}

export function Journeys({ app, canEdit }: { app: Application; canEdit: boolean }) {
  const [editing, setEditing] = useState<string | null>(null); // journey id, "new" or null
  const requirement = (id: string | null) => app.requirements.find((r) => r.id === id)?.text;
  const production = app.environment === "production";

  return (
    <div className="space-y-5">
      {production && app.journeys.some((j) => j.writes) && (
        <p className="rounded-md border border-warn/40 bg-warn/10 p-3 text-sm">
          This application is marked as production, so journeys that type, click or press keys are skipped. Only
          journeys that open pages and check what they show run against production.
        </p>
      )}
      {app.journeys.length > 0 ? (
        <ul className="divide-y divide-line border-b border-line">
          {app.journeys.map((journey) =>
            editing === journey.id ? (
              <li key={journey.id} className="py-4">
                <JourneyForm app={app} journey={journey} onDone={() => setEditing(null)} />
              </li>
            ) : (
              <li key={journey.id} className="flex flex-wrap items-start justify-between gap-3 pb-3 not-first:pt-3">
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-2 text-sm font-medium wrap-anywhere">
                    {journey.status === "draft" ? (
                      <Badge tone="warn">Draft, not run</Badge>
                    ) : (
                      <Badge tone="good">Approved</Badge>
                    )}
                    {journey.writes && <Badge>Types or submits</Badge>}
                    {journey.name}
                  </p>
                  <p className="mt-1 text-sm text-muted wrap-anywhere">
                    {journey.origin === "model" ? "Drafted by a language model. " : ""}
                    {requirement(journey.requirement_id)
                      ? `Checks: ${requirement(journey.requirement_id)}`
                      : "Not linked to a requirement."}
                  </p>
                  <details className="mt-1 text-sm">
                    <summary className="cursor-pointer text-muted">Steps</summary>
                    <pre className="mt-2 overflow-x-auto rounded-md border border-line bg-ground p-3 text-xs" tabIndex={0}>
                      <code>{journey.script}</code>
                    </pre>
                  </details>
                </div>
                {canEdit && (
                  <span className="flex flex-wrap items-center gap-2">
                    {journey.status === "draft" && <Approve app={app} journey={journey} />}
                    <Button variant="secondary" aria-label={`Edit ${journey.name}`} onClick={() => setEditing(journey.id)}>
                      Edit
                    </Button>
                    <ConfirmButton
                      trigger="Delete"
                      triggerLabel={`Delete ${journey.name}`}
                      title={`Delete the journey "${journey.name}"?`}
                      confirmLabel="Delete journey"
                      method="DELETE"
                      path={`/applications/${app.id}/journeys/${journey.id}`}
                    >
                      Past audit results for this journey are kept.
                    </ConfirmButton>
                  </span>
                )}
              </li>
            ),
          )}
        </ul>
      ) : (
        <p className="text-sm text-muted">
          No journeys yet. Without one, the Functional agent only checks that submitted pages load, and every
          requirement is reported as not tested.
        </p>
      )}
      {canEdit &&
        (editing === "new" ? (
          <div className="rounded-md border border-line bg-ground p-4">
            <JourneyForm app={app} onDone={() => setEditing(null)} />
          </div>
        ) : (
          <Button variant="secondary" onClick={() => setEditing("new")}>
            Add a journey
          </Button>
        ))}
    </div>
  );
}
