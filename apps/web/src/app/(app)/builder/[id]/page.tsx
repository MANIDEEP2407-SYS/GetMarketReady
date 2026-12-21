import type { Metadata } from "next";
import Link from "next/link";

import { ConfirmButton } from "@/components/confirm";
import { Badge, PageHeader, Panel } from "@/components/ui";
import { apiGet, getMe } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import { builderStateLabel, builderStateTone, versionKindLabel } from "@/lib/labels";
import type { BuilderChange, BuilderProject, BuilderStatus, BuilderVersion } from "@/lib/types";

import { ChangeForm, PlanActions, StepStatus, VersionActions } from "./controls";

const load = (id: string) => apiGet<BuilderProject>(`/builder/projects/${encodeURIComponent(id)}`);

export async function generateMetadata({ params }: PageProps<"/builder/[id]">): Promise<Metadata> {
  return { title: (await load((await params).id)).name };
}

const statusTone = { added: "good", changed: "warn", deleted: "bad" } as const;

export default async function BuilderProjectPage({ params, searchParams }: PageProps<"/builder/[id]">) {
  const { id } = await params;
  const { version } = await searchParams;
  const [me, project, status] = await Promise.all([getMe(), load(id), apiGet<BuilderStatus>("/builder/status")]);
  const canEdit = me.permissions.includes("edit");
  const versions = project.checkpoints;
  const latest = versions[versions.length - 1];
  const chosen = versions.find((v) => String(v.number) === version) ?? latest;
  const detail = chosen
    ? await apiGet<{ version: BuilderVersion; changes: BuilderChange[] }>(
        `/builder/projects/${project.id}/versions/${chosen.number}`,
      )
    : null;
  const ready = project.state === "ready";
  const atLimit = versions.length >= project.max_checkpoints;

  return (
    <>
      <PageHeader
        title={project.name}
        description={
          <>
            <Link href="/builder" className="text-accent underline underline-offset-4">
              All projects
            </Link>
            {project.application_id && (
              <>
                {" · "}
                <Link href={`/applications/${project.application_id}`} className="text-accent underline underline-offset-4">
                  Its application and audits
                </Link>
              </>
            )}
          </>
        }
        actions={<Badge tone={builderStateTone[project.state]}>{builderStateLabel[project.state]}</Badge>}
      />

      <div className="space-y-6">
        <StepStatus state={project.state} />
        {project.error && (
          <p role="alert" className="rounded-md border border-bad/40 p-4 text-sm">
            {project.error}
          </p>
        )}
        {!status.model && (
          <p role="note" className="rounded-md border border-warn/40 p-4 text-sm">
            No language model is configured on this server, so no step can run.
          </p>
        )}

        <Panel
          title="Description"
          description={`Model spending: $${Number(project.spent_usd).toFixed(2)} of $${Number(project.budget_usd).toFixed(2)}.`}
        >
          <p className="max-w-prose text-sm whitespace-pre-line">{project.prompt}</p>
        </Panel>

        {project.plan && (
          <Panel
            title="Plan"
            description={
              project.plan_approved_at
                ? `Approved ${formatDateTime(project.plan_approved_at)}.`
                : "Written by a language model. Nothing is coded until you approve it. Its features become the app's requirements when it is audited."
            }
          >
            <p className="max-w-prose text-sm">{project.plan.summary}</p>
            <div className="mt-4 grid gap-6 md:grid-cols-2">
              <section>
                <h3 className="text-sm font-semibold">Features</h3>
                <ul className="mt-2 space-y-2 text-sm">
                  {project.plan.features.map((f) => (
                    <li key={f.name}>
                      <span className="font-medium">{f.name}</span>
                      <span className="block text-muted">{f.description}</span>
                    </li>
                  ))}
                </ul>
              </section>
              <section>
                <h3 className="text-sm font-semibold">{plural(project.plan.files.length, "file")}</h3>
                <ul className="mt-2 space-y-1 text-sm">
                  {project.plan.files.map((f) => (
                    <li key={f.path} className="wrap-anywhere">
                      <code className="font-mono text-xs">{f.path}</code>
                      <span className="text-muted"> · {f.purpose}</span>
                    </li>
                  ))}
                </ul>
                <p className="mt-3 text-sm text-muted">
                  To run it yourself: <code className="font-mono text-xs">{project.plan.run}</code>
                </p>
              </section>
            </div>
            {canEdit && project.state === "plan_ready" && (
              <PlanActions projectId={project.id} canReplan={versions.length === 0} />
            )}
          </Panel>
        )}
        {canEdit && project.state === "failed" && !project.plan && (
          <PlanActions projectId={project.id} canReplan />
        )}

        {versions.length > 0 && (
          <Panel
            title="Versions"
            description="Every version is kept. A change or a restore makes a new one; none is ever edited or deleted. Generated code is not run here: running it needs the sandbox runner, which is planned."
          >
            <ol className="space-y-2">
              {[...versions].reverse().map((v) => (
                <li key={v.number}>
                  <Link
                    href={`/builder/${project.id}?version=${v.number}`}
                    aria-current={v.number === chosen?.number ? "true" : undefined}
                    className="block rounded-md border border-line p-3 hover:border-line-strong aria-[current]:border-accent"
                  >
                    <span className="flex flex-wrap items-center gap-2 text-sm font-medium">
                      Version {v.number} <Badge>{versionKindLabel[v.kind]}</Badge>
                      {v.parent_number && <span className="font-normal text-muted">from version {v.parent_number}</span>}
                    </span>
                    {v.request && <span className="mt-1 block text-sm">Asked: {v.request}</span>}
                    <span className="mt-1 block text-sm text-muted">
                      {v.summary} {formatDateTime(v.created_at)}.
                    </span>
                  </Link>
                </li>
              ))}
            </ol>
          </Panel>
        )}

        {detail && chosen && (
          <Panel
            title={`Version ${chosen.number}`}
            description={
              chosen.parent_number
                ? `What changed since version ${chosen.parent_number}.`
                : "Every file, as written from the plan."
            }
            actions={
              <VersionActions
                projectId={project.id}
                number={chosen.number}
                canRestore={canEdit && ready && chosen.number !== latest?.number && !atLimit}
                canAudit={canEdit && ready}
              />
            }
          >
            <ul className="space-y-3">
              {detail.changes.map((c) => (
                <li key={c.path}>
                  <details open={detail.changes.length <= 3}>
                    <summary className="cursor-pointer text-sm">
                      <code className="font-mono text-xs wrap-anywhere">{c.path}</code>{" "}
                      <Badge tone={statusTone[c.status]}>{c.status}</Badge>{" "}
                      <span className="text-muted">
                        +{c.added} −{c.removed}
                      </span>
                    </summary>
                    <pre
                      tabIndex={0}
                      aria-label={`Changes to ${c.path}`}
                      className="mt-2 max-h-96 overflow-auto rounded-md border border-line bg-ground p-3 font-mono text-xs leading-relaxed"
                    >
                      {c.diff.split("\n").map((line, i) => (
                        <span
                          key={i}
                          className={
                            line.startsWith("+") && !line.startsWith("+++")
                              ? "block text-good"
                              : line.startsWith("-") && !line.startsWith("---")
                                ? "block text-bad"
                                : "block"
                          }
                        >
                          {line || " "}
                        </span>
                      ))}
                    </pre>
                    {c.truncated && <p className="mt-1 text-xs text-muted">Shortened. Download the version to see all of it.</p>}
                  </details>
                </li>
              ))}
            </ul>
            <details className="mt-5">
              <summary className="cursor-pointer text-sm text-accent">All {plural(chosen.files.length, "file")}</summary>
              <ul className="mt-2 space-y-1 text-sm">
                {chosen.files.map((f) => (
                  <li key={f.path} className="wrap-anywhere">
                    <a
                      href={`/api/v1/builder/projects/${project.id}/versions/${chosen.number}/files/${f.path}`}
                      className="font-mono text-xs text-accent underline underline-offset-4"
                    >
                      {f.path}
                    </a>
                    <span className="text-muted"> · {f.size.toLocaleString("en")} bytes</span>
                  </li>
                ))}
              </ul>
            </details>
          </Panel>
        )}

        {canEdit && ready && (
          <Panel
            title="Ask for a change"
            description={
              atLimit
                ? `This project has reached its limit of ${project.max_checkpoints} versions.`
                : "The model changes the files of the version you pick, and the result becomes a new version."
            }
          >
            {!atLimit && (
              <ChangeForm projectId={project.id} versions={versions.map((v) => v.number)} />
            )}
          </Panel>
        )}

        {canEdit && (
          <ConfirmButton
            trigger="Delete this project"
            variant="danger"
            title={`Delete ${project.name}?`}
            confirmLabel="Delete project"
            method="DELETE"
            path={`/builder/projects/${project.id}`}
            redirectTo="/builder"
          >
            Its plan and every version are deleted. An application made from it, with its audits, stays.
          </ConfirmButton>
        )}
      </div>
    </>
  );
}
