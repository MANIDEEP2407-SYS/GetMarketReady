import type { Metadata } from "next";
import Link from "next/link";

import { Badge, ButtonLink, Empty, PageHeader, Panel } from "@/components/ui";
import { apiGet, getMe } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import { builderStateLabel, builderStateTone } from "@/lib/labels";
import type { BuilderProjectSummary, BuilderStatus } from "@/lib/types";

export const metadata: Metadata = { title: "Builder" };

export default async function Builder() {
  const [me, projects, status] = await Promise.all([
    getMe(),
    apiGet<BuilderProjectSummary[]>("/builder/projects"),
    apiGet<BuilderStatus>("/builder/status"),
  ]);
  const canEdit = me.permissions.includes("edit");
  const start = canEdit && <ButtonLink href="/builder/new">Describe an app</ButtonLink>;
  return (
    <>
      <PageHeader
        title="Builder"
        description="Describe an app. A language model plans it, writes it once you approve the plan, and changes it when you ask. Every version is kept, and any version can go through the same audit as a submitted app."
        actions={start}
      />
      <div className="space-y-6">
        {!status.model && (
          <p role="note" className="rounded-md border border-warn/40 p-4 text-sm">
            No language model is configured on this server, so the builder cannot write code. Projects can be
            created, and each step will say why it did not run.
          </p>
        )}
        <p role="note" className="rounded-md border border-line p-4 text-sm text-muted">
          Generated code is stored and audited from its source. It is never run here: running and testing it needs
          the sandbox runner, which is planned.
        </p>
        <Panel title={plural(projects.length, "project")}>
          {projects.length ? (
            <ul className="divide-y divide-line">
              {projects.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <Link href={`/builder/${p.id}`} className="font-medium text-accent underline-offset-4 hover:underline">
                      {p.name}
                    </Link>
                    <p className="text-sm text-muted">Updated {formatDateTime(p.updated_at)}</p>
                  </div>
                  <Badge tone={builderStateTone[p.state]}>{builderStateLabel[p.state]}</Badge>
                </li>
              ))}
            </ul>
          ) : (
            <Empty title="No projects yet" action={start}>
              Describe what the app should do and who it is for. You will see the plan before any code is written.
            </Empty>
          )}
        </Panel>
      </div>
    </>
  );
}
