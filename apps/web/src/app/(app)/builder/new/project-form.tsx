"use client";

import { useRouter } from "next/navigation";

import { Form, Input, Textarea } from "@/components/form";
import { ButtonLink } from "@/components/ui";
import { send } from "@/lib/client";
import type { BuilderProject } from "@/lib/types";

export function ProjectForm() {
  const router = useRouter();
  return (
    <Form
      submitLabel="Plan it"
      pendingLabel="Starting…"
      actions={
        <ButtonLink href="/builder" variant="quiet">
          Cancel
        </ButtonLink>
      }
      onSubmit={async (data) => {
        const project = await send<BuilderProject>("POST", "/builder/projects", {
          name: data.get("name"),
          prompt: data.get("prompt"),
        });
        router.push(`/builder/${project.id}`);
      }}
      className="max-w-2xl space-y-5"
    >
      <Input label="Name" name="name" required maxLength={120} autoComplete="off" />
      <Textarea
        label="What should it do?"
        name="prompt"
        required
        maxLength={5000}
        rows={8}
        hint="The features people will use, who they are, and anything it must or must not do. Do not include passwords or keys."
      />
    </Form>
  );
}
