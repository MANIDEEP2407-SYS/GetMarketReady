import type { Metadata } from "next";

import { PageHeader } from "@/components/ui";
import { apiGet } from "@/lib/api";
import type { Application } from "@/lib/types";

import { ApplicationForm } from "../../application-form";

export const metadata: Metadata = { title: "Edit application" };

export default async function EditApplication({ params }: PageProps<"/applications/[id]/edit">) {
  const { id } = await params;
  const application = await apiGet<Application>(`/applications/${encodeURIComponent(id)}`);
  return (
    <>
      <PageHeader title={`Edit ${application.name}`} />
      <ApplicationForm application={application} />
    </>
  );
}
