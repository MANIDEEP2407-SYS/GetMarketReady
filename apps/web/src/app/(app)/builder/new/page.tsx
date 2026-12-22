import type { Metadata } from "next";

import { PageHeader } from "@/components/ui";

import { ProjectForm } from "./project-form";

export const metadata: Metadata = { title: "Describe an app" };

export default function NewProject() {
  return (
    <>
      <PageHeader
        title="Describe an app"
        description="Say what it should do and who uses it. You will see a plan, with its features and files, before any code is written."
      />
      <ProjectForm />
    </>
  );
}
