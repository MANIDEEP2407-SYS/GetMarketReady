import type { Metadata } from "next";

import { ApplicationList } from "@/components/application-list";
import { ButtonLink, PageHeader, Panel } from "@/components/ui";
import { apiGet, getMe } from "@/lib/api";
import { plural } from "@/lib/format";
import type { ApplicationSummary } from "@/lib/types";

export const metadata: Metadata = { title: "Applications" };

export default async function Applications() {
  const [me, applications] = await Promise.all([
    getMe(),
    apiGet<ApplicationSummary[]>("/applications"),
  ]);
  const canEdit = me.permissions.includes("edit");
  return (
    <>
      <PageHeader
        title="Applications"
        actions={canEdit && <ButtonLink href="/applications/new">Submit an application</ButtonLink>}
      />
      <Panel title={plural(applications.length, "application")}>
        <ApplicationList applications={applications} canEdit={canEdit} />
      </Panel>
    </>
  );
}
