import type { Metadata } from "next";
import Link from "next/link";

import { ActivityList } from "@/components/activity-list";
import { ApplicationList } from "@/components/application-list";
import { ButtonLink, Empty, PageHeader, Panel } from "@/components/ui";
import { apiGet, getCapabilities, getMe } from "@/lib/api";
import { plural } from "@/lib/format";
import type { ActivityPage, ApplicationSummary } from "@/lib/types";

export const metadata: Metadata = { title: "Dashboard" };

const more = "flex min-h-11 items-center text-sm text-accent hover:underline";

export default async function Dashboard() {
  const [me, applications, activity, capabilities] = await Promise.all([
    getMe(),
    apiGet<ApplicationSummary[]>("/applications"),
    apiGet<ActivityPage>("/activity?limit=5"),
    getCapabilities(),
  ]);
  const canEdit = me.permissions.includes("edit");
  const ready = applications.filter((a) => a.source_kinds.some((k) => k !== "document")).length;
  const firstAgent = capabilities
    ?.filter((c) => c.id.startsWith("agent."))
    .sort((a, b) => a.milestone - b.milestone)[0];

  return (
    <>
      <PageHeader
        title="Dashboard"
        description={
          applications.length
            ? `${plural(applications.length, "application")}, ${ready} with a URL or source code to audit.`
            : "Submit your first application to get started."
        }
        actions={canEdit && applications.length > 0 && <ButtonLink href="/applications/new">Submit an application</ButtonLink>}
      />
      <div className="space-y-6">
        <Panel
          title="Applications"
          actions={
            applications.length > 5 && (
              <Link href="/applications" className={more}>
                View all {applications.length}
              </Link>
            )
          }
        >
          <ApplicationList applications={applications.slice(0, 5)} canEdit={canEdit} />
        </Panel>
        <div className="grid gap-6 lg:grid-cols-2">
          <Panel title="Audit results">
            <Empty title="No audits have run">
              Readiness scores, vulnerabilities and failed tests will appear here.
              {firstAgent?.status === "planned" &&
                ` Audits cannot run yet: the first agent is planned for milestone ${firstAgent.milestone}.`}
            </Empty>
          </Panel>
          <Panel
            title="Recent activity"
            actions={
              <Link href="/activity" className={more}>
                View all
              </Link>
            }
          >
            <ActivityList events={activity.items} />
          </Panel>
        </div>
      </div>
    </>
  );
}
