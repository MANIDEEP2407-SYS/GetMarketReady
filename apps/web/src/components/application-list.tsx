import Link from "next/link";

import { formatDate } from "@/lib/format";
import { environmentLabel, sourceLabel } from "@/lib/labels";
import type { ApplicationSummary } from "@/lib/types";

import { Badge, ButtonLink, Empty } from "./ui";

export function ApplicationList({
  applications,
  canEdit,
}: {
  applications: ApplicationSummary[];
  canEdit: boolean;
}) {
  if (!applications.length) {
    return (
      <Empty
        title="No applications yet"
        action={canEdit && <ButtonLink href="/applications/new">Submit an application</ButtonLink>}
      >
        Describe an application and add its URL, repository or source code to get it ready for an audit.
      </Empty>
    );
  }
  return (
    <ul className="divide-y divide-line">
      {applications.map((app) => (
        <li key={app.id} className="relative flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-4 first:pt-0 last:pb-0">
          <div className="min-w-0 flex-1 basis-64">
            <Link
              href={`/applications/${app.id}`}
              className="font-medium wrap-anywhere after:absolute after:inset-0 hover:underline"
            >
              {app.name}
            </Link>
            <p className="truncate text-sm text-muted">{app.description}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {app.source_kinds.length ? (
              app.source_kinds.map((kind) => <Badge key={kind}>{sourceLabel[kind]}</Badge>)
            ) : (
              <Badge tone="warn">No source</Badge>
            )}
            <span className="text-xs text-muted">
              {environmentLabel[app.environment]}, added {formatDate(app.created_at)}
            </span>
          </div>
        </li>
      ))}
    </ul>
  );
}
