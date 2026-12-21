import type { Metadata } from "next";
import Link from "next/link";

import { ActivityList } from "@/components/activity-list";
import { ApplicationList } from "@/components/application-list";
import { Badge, ButtonLink, Empty, PageHeader, Panel } from "@/components/ui";
import { apiGet, getMe } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import { auditStateLabel, auditStateTone } from "@/lib/labels";
import type { ActivityPage, ApplicationSummary, RecentAudit } from "@/lib/types";

export const metadata: Metadata = { title: "Dashboard" };

const more = "flex min-h-11 items-center text-sm text-accent hover:underline";

export default async function Dashboard() {
  const [me, applications, activity, audits] = await Promise.all([
    getMe(),
    apiGet<ApplicationSummary[]>("/applications"),
    apiGet<ActivityPage>("/activity?limit=5"),
    apiGet<RecentAudit[]>("/audits?limit=5"),
  ]);
  const canEdit = me.permissions.includes("edit");
  const ready = applications.filter((a) => a.source_kinds.some((k) => k !== "document")).length;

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
          <Panel title="Recent audits" description="The Network, Security, Functional and Product agents run so far; audits are not scored yet.">
            {audits.length ? (
              <ul className="divide-y divide-line">
                {audits.map((audit) => (
                  <li key={audit.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-3 first:pt-0 last:pb-0">
                    <span>
                      <Link href={`/audits/${audit.id}`} className="font-medium text-accent underline-offset-4 hover:underline">
                        {audit.application_name}
                      </Link>
                      <span className="block text-sm text-muted">
                        {formatDateTime(audit.created_at)}
                        {audit.state === "complete" && ` · ${plural(audit.findings, "finding")}`}
                      </span>
                    </span>
                    <Badge tone={auditStateTone[audit.state]}>{auditStateLabel[audit.state]}</Badge>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty title="No audits have run">
                Open an application with source code and choose Run an audit. The map and findings appear here.
              </Empty>
            )}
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
