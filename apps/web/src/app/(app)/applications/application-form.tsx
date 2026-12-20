"use client";

import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { Form, Input, Select, Textarea } from "@/components/form";
import { ButtonLink } from "@/components/ui";
import { send } from "@/lib/client";
import { environmentLabel } from "@/lib/labels";
import type { Application, RequirementKind } from "@/lib/types";

const lines = (value: FormDataEntryValue | null) =>
  String(value ?? "")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

function Group({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <fieldset className="grid gap-5 border-t border-line pt-6 pb-4 lg:grid-cols-[14rem_1fr] lg:gap-10">
      <legend className="sr-only">{title}</legend>
      <div>
        <h2 className="font-semibold" aria-hidden>
          {title}
        </h2>
        <p className="mt-1 text-sm text-muted">{description}</p>
      </div>
      <div className="space-y-5">{children}</div>
    </fieldset>
  );
}

export function ApplicationForm({ application }: { application?: Application }) {
  const router = useRouter();
  const existing = (kind: RequirementKind) =>
    application?.requirements
      .filter((r) => r.kind === kind)
      .map((r) => r.text)
      .join("\n");

  return (
    <Form
      submitLabel={application ? "Save changes" : "Save and add a source"}
      pendingLabel="Saving…"
      actions={
        <ButtonLink href={application ? `/applications/${application.id}` : "/applications"} variant="quiet">
          Cancel
        </ButtonLink>
      }
      onSubmit={async (data) => {
        const body = {
          name: data.get("name"),
          description: data.get("description"),
          target_audience: data.get("target_audience"),
          main_purpose: data.get("main_purpose"),
          environment: data.get("environment"),
          expected_features: lines(data.get("expected_features")),
          user_journeys: lines(data.get("user_journeys")),
          external_services: lines(data.get("external_services")),
        };
        const saved = application
          ? await send<Application>("PUT", `/applications/${application.id}`, body)
          : await send<Application>("POST", "/applications", body);
        router.push(`/applications/${saved.id}`);
        router.refresh();
      }}
    >
      <Group title="About the application" description="Agents use this to judge what matters.">
        <Input label="Name" name="name" required maxLength={120} defaultValue={application?.name} />
        <Textarea
          label="Description"
          name="description"
          required
          maxLength={5000}
          defaultValue={application?.description}
          hint="What it does, in a few sentences."
        />
        <Input
          label="Main purpose (optional)"
          name="main_purpose"
          maxLength={5000}
          defaultValue={application?.main_purpose}
          hint="The one problem it has to solve."
        />
        <Input
          label="Intended audience (optional)"
          name="target_audience"
          maxLength={5000}
          defaultValue={application?.target_audience}
        />
        <Select
          label="Testing environment"
          name="environment"
          defaultValue={application?.environment ?? "staging"}
          hint="Staging is safest. Tests that write data should not run against production."
        >
          {Object.entries(environmentLabel).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </Group>
      <Group
        title="Expected behaviour"
        description="Each line becomes something to check. The more specific, the better the tests."
      >
        <Textarea
          label="Expected features (optional)"
          name="expected_features"
          rows={5}
          defaultValue={existing("feature")}
          placeholder={"Registration rejects an email that is already used\nOrders can be cancelled before dispatch"}
          hint="One per line."
        />
        <Textarea
          label="User journeys (optional)"
          name="user_journeys"
          rows={4}
          defaultValue={existing("journey")}
          placeholder="Find a product, add it to the basket and pay"
          hint="One per line."
        />
        <Textarea
          label="Known external services (optional)"
          name="external_services"
          defaultValue={existing("external_service")}
          placeholder="Stripe"
          hint="One per line. Anything not listed here can be flagged as unexpected."
        />
      </Group>
    </Form>
  );
}
