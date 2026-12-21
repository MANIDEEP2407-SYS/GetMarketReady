import type { Metadata } from "next";
import Link from "next/link";

import { ConfirmButton } from "@/components/confirm";
import { Badge, ButtonLink, PageHeader, Panel } from "@/components/ui";
import { apiGet, getCapabilities, getMe } from "@/lib/api";
import { formatBytes, formatDate, formatDateTime, plural } from "@/lib/format";
import {
  auditStateLabel,
  auditStateTone,
  cycleStateLabel,
  environmentLabel,
  outcomeLabel,
  requirementLabel,
  sourceLabel,
} from "@/lib/labels";
import type { Application, AuditSummary, CiOverview, CycleSummary, RequirementKind, Source } from "@/lib/types";

import { AuthorizeForm } from "./authorize-form";
import { CiTokenForm } from "./ci";
import { Journeys } from "./journeys";
import { SourceForm } from "./source-form";
import { StartAuditButton } from "./start-audit";
import { VerifyHost } from "./verify-host";

const load = (id: string) => apiGet<Application>(`/applications/${encodeURIComponent(id)}`);

export async function generateMetadata({ params }: PageProps<"/applications/[id]">): Promise<Metadata> {
  return { title: (await load((await params).id)).name };
}

function sourceFacts({ kind, facts, locator, size_bytes }: Source): string[] {
  switch (kind) {
    case "url":
      return [locator ?? "", "not visited yet"];
    case "github":
      return [
        `${facts.ref} at ${facts.commit_sha?.slice(0, 7)}`,
        ...(facts.primary_language ? [`mostly ${facts.primary_language}`] : []),
      ];
    case "archive":
      return [
        plural(facts.file_count ?? 0, "file"),
        `${formatBytes(size_bytes ?? 0)} compressed`,
        Object.entries(facts.extensions ?? {})
          .slice(0, 4)
          .map(([extension, count]) => `${count} ${extension}`)
          .join(", "),
      ];
    case "document":
      return [formatBytes(size_bytes ?? 0)];
  }
}

export default async function ApplicationPage({ params }: PageProps<"/applications/[id]">) {
  const { id } = await params;
  const [me, app, statement, capabilities, audits, cycles, ci] = await Promise.all([
    getMe(),
    load(id),
    apiGet<{ version: string; text: string }>("/applications/authorization-statement"),
    getCapabilities(),
    apiGet<AuditSummary[]>(`/applications/${encodeURIComponent(id)}/audits`),
    apiGet<CycleSummary[]>(`/applications/${encodeURIComponent(id)}/cycles`),
    apiGet<CiOverview>(`/applications/${encodeURIComponent(id)}/ci`),
  ]);
  const can = (permission: (typeof me.permissions)[number]) => me.permissions.includes(permission);

  const now = new Date().toISOString();
  const consent = app.authorizations.map((a) => ({
    ...a,
    state: a.revoked_at ? "Ended" : a.expires_at < now ? "Expired" : "Active",
  }));
  const active = new Set(consent.filter((a) => a.state === "Active").map((a) => a.target_host));
  const hosts = [...new Set(app.sources.flatMap((s) => (s.kind === "url" ? [s.label] : [])))];
  const unauthorized = hosts.filter((h) => !active.has(h));
  const auditable = app.sources.some((s) => s.kind !== "document");
  const hasCode = app.sources.some((s) => s.kind === "archive" || s.kind === "github");
  const planned = capabilities
    ?.filter((c) => /^agent\.[a-z]+$/.test(c.id) && c.status === "planned")
    .sort((a, b) => a.milestone - b.milestone);
  const running = audits.find((a) => a.state === "queued" || a.state === "running");

  const checklist = [
    { done: app.requirements.length > 0, label: "Expected behaviour described" },
    { done: auditable, label: "URL or source code added" },
    { done: active.size > 0, label: "Live checks authorized (optional)" },
    {
      done: app.verifications.some((v) => v.verified_at && active.has(v.host)),
      label: "Control of an authorized host proven (optional)",
    },
    {
      done: app.journeys.some((j) => j.status === "approved"),
      label: "Journeys written for the live site (optional)",
    },
  ];

  return (
    <>
      <PageHeader
        title={app.name}
        description={app.description}
        actions={
          <>
            {can("edit") && (
              <ButtonLink href={`/applications/${app.id}/edit`} variant="secondary">
                Edit
              </ButtonLink>
            )}
            {can("delete") && (
              <ConfirmButton
                trigger="Delete"
                variant="danger"
                title={`Delete ${app.name}?`}
                confirmLabel="Delete application"
                method="DELETE"
                path={`/applications/${app.id}`}
                redirectTo="/applications"
              >
                This permanently deletes the application and every file uploaded to it. The activity log keeps
                a record that it existed.
              </ConfirmButton>
            )}
          </>
        }
      />

      <div className="space-y-6">
        <Panel title="Readiness for an audit">
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {checklist.map((item) => (
              <li key={item.label} className="flex items-start gap-2 text-sm">
                <Badge tone={item.done ? "good" : "neutral"}>{item.done ? "Done" : "To do"}</Badge>
                {item.label}
              </li>
            ))}
          </ul>
          <p className="mt-4 border-t border-line pt-4 text-sm text-muted">
            {hasCode
              ? "The Network and Security agents read the source code. On live sites you have authorized and proven control of, the Security agent runs passive checks, the Functional agent runs your journeys in a browser and the Product agent measures pages. "
              : "With only a URL, the audit can check the live site and run journeys (once authorized and proven) but cannot map or scan code. "}
            {planned?.length
              ? `Not yet available: ${planned.map((c) => c.name.toLowerCase()).join(", ")}.`
              : ""}
          </p>
        </Panel>

        <Panel
          title="Audits"
          description="An audit runs four agents. Network maps endpoints, outbound calls, datastores and third parties from your source code. Security checks the code, its pinned dependencies and any authorized, verified live host. Functional opens that host in a browser and runs your journeys. Product measures its pages for accessibility, speed and phone layout. Then the Chief agent checks where they disagree and scores each dimension. Every result links to the evidence for it."
          actions={
            can("edit") && (
              <StartAuditButton
                applicationId={app.id}
                disabledReason={
                  running ? "An audit is already running." : !app.sources.length ? "Add a source first." : undefined
                }
              />
            )
          }
        >
          {audits.length ? (
            <ul className="divide-y divide-line">
              {audits.map((audit) => (
                <li key={audit.id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
                  <Link href={`/audits/${audit.id}`} className="text-sm font-medium text-accent underline-offset-4 hover:underline">
                    Audit started {formatDateTime(audit.created_at)}
                    {audit.trigger === "ci" && ", by CI"}
                  </Link>
                  <span className="flex items-center gap-2 text-sm text-muted">
                    {audit.error}
                    <Badge tone={auditStateTone[audit.state]}>{auditStateLabel[audit.state]}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">No audits yet.</p>
          )}
        </Panel>

        {cycles.length > 0 && (
          <Panel
            title="Improvement cycles"
            description="Findings chosen for a fix, and what the re-audit showed for each. Start one from a completed audit."
          >
            <ul className="divide-y divide-line">
              {cycles.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
                  <Link href={`/cycles/${c.id}`} className="text-sm font-medium text-accent underline-offset-4 hover:underline">
                    Cycle {c.number}: {plural(c.findings, "finding")}
                  </Link>
                  <span className="flex flex-wrap items-center gap-2 text-sm text-muted">
                    {(["resolved", "not_resolved", "regressed", "not_checked"] as const)
                      .filter((o) => c.outcomes[o])
                      .map((o) => `${c.outcomes[o]} ${outcomeLabel[o].toLowerCase()}`)
                      .join(", ")}
                    <Badge tone={c.state === "complete" ? "good" : "neutral"}>{cycleStateLabel[c.state]}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          </Panel>
        )}

        <Panel title="Sources" description="What the agents will examine.">
          {app.sources.length > 0 && (
            <ul className="mb-5 divide-y divide-line border-b border-line">
              {app.sources.map((source) => (
                <li key={source.id} className="flex items-center justify-between gap-4 pb-3 not-first:pt-3">
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-2 text-sm font-medium wrap-anywhere">
                      <Badge>{sourceLabel[source.kind]}</Badge>
                      {source.label}
                    </p>
                    <p className="mt-1 text-sm text-muted wrap-anywhere">
                      {sourceFacts(source).filter(Boolean).join(" · ")}
                    </p>
                    {source.sha256 && (
                      <p className="mt-1 truncate font-mono text-xs text-muted">SHA-256 {source.sha256}</p>
                    )}
                  </div>
                  {can("edit") && (
                    <ConfirmButton
                      trigger="Remove"
                      triggerLabel={`Remove ${source.label}`}
                      title={`Remove ${source.label}?`}
                      confirmLabel="Remove source"
                      method="DELETE"
                      path={`/applications/${app.id}/sources/${source.id}`}
                    >
                      {source.kind === "url"
                        ? "If this is the last URL on its host, any testing authorization for that host also ends."
                        : source.sha256
                          ? "The uploaded file is permanently deleted."
                          : "The repository itself is not affected."}
                    </ConfirmButton>
                  )}
                </li>
              ))}
            </ul>
          )}
          {can("edit") ? (
            <SourceForm applicationId={app.id} />
          ) : (
            !app.sources.length && <p className="text-sm text-muted">No sources have been added.</p>
          )}
        </Panel>

        <Panel
          title="Journeys"
          description="Step-by-step paths through your live site, such as signing in or checking out. The Functional agent runs approved journeys in a headless browser on the authorized, verified host, and records a trace and screenshot of every run. Drafts never run until someone approves them."
        >
          <Journeys app={app} canEdit={can("edit")} />
        </Panel>

        <Panel
          title="Live checks"
          description="Agents contact a live site only when you have authorized testing of its host and proven you control it. The Security agent's checks are passive and read-only: headers, TLS, cookies, CORS and two well-known exposed files. The Functional and Product agents' browser can reach only that host. Without both steps, agents only read what you submit."
        >
          {consent.length > 0 && (
            <ul className="mb-5 divide-y divide-line border-b border-line">
              {consent.map((a) => (
                <li key={a.id} className="flex items-center justify-between gap-4 pb-3 not-first:pt-3">
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-center gap-2 text-sm font-medium wrap-anywhere">
                      <Badge tone={a.state === "Active" ? "good" : "neutral"}>{a.state}</Badge>
                      {a.target_host}
                    </p>
                    <p className="mt-1 text-sm text-muted wrap-anywhere">
                      By {a.granted_by_email} on {formatDateTime(a.granted_at)}.{" "}
                      {a.revoked_at
                        ? `Ended ${formatDate(a.revoked_at)}.`
                        : `${a.state === "Expired" ? "Expired" : "Expires"} ${formatDate(a.expires_at)}.`}
                    </p>
                  </div>
                  {a.state === "Active" && can("authorize_testing") && (
                    <ConfirmButton
                      trigger="Revoke"
                      triggerLabel={`Revoke authorization for ${a.target_host}`}
                      title={`Stop active testing of ${a.target_host}?`}
                      confirmLabel="Revoke authorization"
                      method="POST"
                      path={`/applications/${app.id}/authorizations/${a.id}/revoke`}
                    >
                      No new active tests may start. You can authorize testing again later.
                    </ConfirmButton>
                  )}
                </li>
              ))}
            </ul>
          )}
          {can("authorize_testing") && active.size > 0 && (
            <div className="mb-5 space-y-5 border-b border-line pb-5">
              <h3 className="text-sm font-semibold">Proof of control</h3>
              {[...active].map((host) => (
                <VerifyHost
                  key={host}
                  applicationId={app.id}
                  host={host}
                  verification={app.verifications.find((v) => v.host === host)}
                />
              ))}
            </div>
          )}
          {!can("authorize_testing") ? (
            <p className="text-sm text-muted">Only workspace owners and admins can authorize testing.</p>
          ) : unauthorized.length ? (
            <AuthorizeForm
              key={unauthorized.join()}
              applicationId={app.id}
              hosts={unauthorized}
              statement={statement}
            />
          ) : (
            <p className="text-sm text-muted">
              {hosts.length
                ? "Every submitted host is authorized."
                : "Add a URL source first. Authorization always covers one specific host."}
            </p>
          )}
        </Panel>

        <Panel
          title="CI gate"
          description="A build submits its code, and the gate fails it only for new or worse verified findings. Hypotheses and model opinions never block."
        >
          {ci.runs.length > 0 && (
            <ul className="mb-5 divide-y divide-line">
              {ci.runs.map((run) => (
                <li key={run.audit_id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0">
                  <Link
                    href={`/audits/${run.audit_id}`}
                    className="text-sm font-medium wrap-anywhere text-accent underline-offset-4 hover:underline"
                  >
                    {run.branch} at {run.commit_sha.slice(0, 7)}
                  </Link>
                  <span className="flex flex-wrap items-center gap-2 text-sm text-muted">
                    {run.base_branch ? `compared with ${run.base_branch}` : "baseline"}, {formatDateTime(run.created_at)}
                    <Badge tone={auditStateTone[run.state]}>{auditStateLabel[run.state]}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          )}
          {ci.tokens.length > 0 && (
            <ul className="mb-5 divide-y divide-line">
              {ci.tokens.map((token) => (
                <li key={token.id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0">
                  <div className="min-w-0 text-sm">
                    <p className="font-medium wrap-anywhere">{token.name}</p>
                    <p className="text-muted">
                      Token until {formatDate(token.expires_at)},{" "}
                      {token.last_used_at ? `last used ${formatDateTime(token.last_used_at)}` : "never used"}
                    </p>
                  </div>
                  {me.permissions.includes("manage_members") && (
                    <ConfirmButton
                      trigger="Revoke"
                      triggerLabel={`Revoke the token ${token.name}`}
                      title={`Revoke ${token.name}?`}
                      confirmLabel="Revoke it"
                      method="DELETE"
                      path={`/applications/${app.id}/ci/tokens/${token.id}`}
                    >
                      Builds that use it stop working at once.
                    </ConfirmButton>
                  )}
                </li>
              ))}
            </ul>
          )}
          {me.permissions.includes("manage_members") ? (
            <CiTokenForm applicationId={app.id} />
          ) : (
            <p className="text-sm text-muted">Admins and owners make the tokens that builds use.</p>
          )}
        </Panel>

        <Panel title="Context">
          <dl className="grid gap-6 sm:grid-cols-2">
            {[
              ["Main purpose", app.main_purpose],
              ["Intended audience", app.target_audience],
              ["Testing environment", environmentLabel[app.environment]],
            ].map(([term, value]) => (
              <div key={term}>
                <dt className="text-sm text-muted">{term}</dt>
                <dd className="mt-1 wrap-anywhere">{value || "Not given"}</dd>
              </div>
            ))}
            {(Object.keys(requirementLabel) as RequirementKind[]).map((kind) => {
              const items = app.requirements.filter((r) => r.kind === kind);
              return (
                <div key={kind}>
                  <dt className="text-sm text-muted">{requirementLabel[kind]}</dt>
                  <dd className="mt-1 wrap-anywhere">
                    {items.length ? (
                      <ul className="list-disc space-y-1 pl-5">
                        {items.map((r) => (
                          <li key={r.id}>{r.text}</li>
                        ))}
                      </ul>
                    ) : (
                      "Not given"
                    )}
                  </dd>
                </div>
              );
            })}
          </dl>
        </Panel>
      </div>
    </>
  );
}
