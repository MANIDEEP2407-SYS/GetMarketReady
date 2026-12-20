import type { Metadata } from "next";

import { PageHeader } from "@/components/ui";

import { ApplicationForm } from "../application-form";

export const metadata: Metadata = { title: "Submit an application" };

export default function NewApplication() {
  return (
    <>
      <PageHeader
        title="Submit an application"
        description="Describe it first. Next you add a URL, repository or source code, and authorize testing."
      />
      <ApplicationForm />
    </>
  );
}
