import type { Metadata } from "next";
import Link from "next/link";

import { ConfirmButton } from "@/components/confirm";
import { Badge, PageHeader, Panel } from "@/components/ui";
import { apiGet, getMe } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import { auditStateLabel, cycleStateLabel, outcomeLabel, outcomeTone, severityTone } from "@/lib/labels";
import type { BriefFinding, Cycle } from "@/lib/types";

import { FixForm, ReauditButton, Waiting } from "./controls";

const load = (id: string) => apiGet<Cycle>(`/cycles/${encodeURIComponent(id)}`);

export async function generateMetadata({ params }: PageProps<"/cycles/[id]">): Promise<Metadata> {
  const cycle = await load((await params).id);
  return { title: `Improvement cycle ${cycle.number} of ${cycle.application_name}` };
}

const link = "text-accent underline underline-offset-4";

function FindingLine({ finding, audit }: { finding: BriefFinding; audit: string }) {
  return (
    <Link href={`/audits/${audit}#finding-${finding.id}`} className={link}>
      {finding.title}
      {finding.subject ? ` (${finding.subject})` : ""}
    </Link>
  );
}

export default async function CyclePage({ params }: PageProps<"/cycles/[id]">) {
  const { id } = await params;
  const [me, cycle] = await Promise.all([getMe(), load(id)]);
  const canEdit = me.permissions.includes("edit");
  const open = cycle.state === "open";
  const followupRunning = cycle.followup_state === "queued" || cycle.followup_state === "running";
  const followupStopped = cycle.followup_state === "failed" || cycle.followup_state === "cancelled";
  const canReaudit = open && (!cycle.followup_audit_id || followupStopped);
  const builderBusy = cycle.builder_state === "changing";
  const isBuilderApp = cycle.builder_project_id !== null;

  return (
    <>
      <PageHeader
        title={`Improvement cycle ${cycle.number}`}
        description={
          <>
            <Link href={`/applications/${cycle.application_id}`} className={link}>
              {cycle.application_name}
            </Link>
            {" · "}started {formatDateTime(cycle.created_at)} from{" "}
            <Link href={`/audits/${cycle.baseline_audit_id}`} className={link}>
              this audit
            </Link>
          </>
        }
        actions={<Badge tone={cycle.state === "complete" ? "good" : "neutral"}>{cycleStateLabel[cycle.state]}</Badge>}
      />

      <div className="space-y-6">
        <Waiting
          active={open && (builderBusy || followupRunning)}
          text={
            builderBusy
              ? "The builder is making the fix. This page updates by itself."
              : "The re-audit is running. This page updates by itself."
          }
        />

        <Panel
          title={plural(cycle.findings, "chosen finding")}
          description={
            cycle.state === "complete"
              ? "Decided from the re-audit's evidence only. Resolved means the same agent ran the same kinds of check, on source it could read, and did not find it again; when it could not, the finding is marked not checked again rather than guessed."
              : "Each finding gets its outcome when the re-audit completes."
          }
        >
          <ul className="space-y-3">
            {cycle.chosen.map((c) => (
              <li key={c.finding.id} className="rounded-md border border-line p-4">
                <p className="flex flex-wrap items-center gap-2">
                  {c.outcome ? (
                    <Badge tone={outcomeTone[c.outcome]}>{outcomeLabel[c.outcome]}</Badge>
                  ) : (
                    <Badge>Waiting for the re-audit</Badge>
                  )}
                  <Badge tone={severityTone[c.finding.severity]}>{c.finding.severity}</Badge>
                  <FindingLine finding={c.finding} audit={cycle.baseline_audit_id} />
                </p>
                {c.note && <p className="mt-2 text-sm">{c.note}</p>}
                {c.outcome && cycle.followup_audit_id && (
                  <details className="mt-2 text-sm">
                    <summary className="cursor-pointer text-accent">What this rests on</summary>
                    <div className="mt-2 space-y-2 text-muted">
                      {c.followup_finding_ids.length > 0 && (
                        <p>
                          {plural(c.followup_finding_ids.length, "finding")} of the re-audit, with{" "}
                          {plural(c.evidence_ids.length, "evidence record")}:{" "}
                          {c.followup_finding_ids.map((f, i) => (
                            <span key={f}>
                              {i > 0 && ", "}
                              <Link href={`/audits/${cycle.followup_audit_id}#finding-${f}`} className={link}>
                                finding {i + 1}
                              </Link>
                            </span>
                          ))}
                          .
                        </p>
                      )}
                      {c.basis && (
                        <>
                          <p>
                            Kinds of check the baseline&apos;s {c.basis.agent} agent ran:{" "}
                            {c.basis.baseline_checks.length ? c.basis.baseline_checks.join("; ") : "none"}.
                          </p>
                          {c.basis.missing_checks.length > 0 && (
                            <p>Not repeated in the re-audit: {c.basis.missing_checks.join("; ")}.</p>
                          )}
                          {c.basis.unread_source.length > 0 && (
                            <p className="wrap-anywhere">
                              Not readable in the re-audit: {c.basis.unread_source.join("; ")}.
                            </p>
                          )}
                          {c.basis.followup_sources.length > 0 && (
                            <p>
                              Re-audited source:{" "}
                              {c.basis.followup_sources
                                .map((s) => `${s.label ?? "source"}${s.sha256 ? ` (${s.sha256.slice(0, 12)})` : ""}`)
                                .join(", ")}
                              .
                            </p>
                          )}
                        </>
                      )}
                    </div>
                  </details>
                )}
              </li>
            ))}
          </ul>
        </Panel>

        {cycle.changes && (
          <Panel
            title="Other changes in the re-audit"
            description={`New findings are listed only for agents whose first run would have found them, because it made the same kinds of check on readable source: ${cycle.changes.compared_agents.join(", ") || "none"}.`}
          >
            {cycle.changes.returned.length > 0 && (
              <section className="mb-4">
                <h3 className="text-sm font-semibold text-bad">Came back after an earlier cycle resolved them</h3>
                <ul className="mt-2 space-y-1 text-sm">
                  {cycle.changes.returned.map((f) => (
                    <li key={f.id}>
                      <FindingLine finding={f} audit={cycle.followup_audit_id!} />
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <h3 className="text-sm font-semibold">New in the re-audit</h3>
            {cycle.changes.introduced.length ? (
              <ul className="mt-2 space-y-1 text-sm">
                {cycle.changes.introduced.map((f) => (
                  <li key={f.id} className="flex flex-wrap items-center gap-2">
                    <Badge tone={severityTone[f.severity]}>{f.severity}</Badge>
                    <FindingLine finding={f} audit={cycle.followup_audit_id!} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-sm text-muted">None.</p>
            )}
            <p className="mt-4 text-sm">
              <Link href={`/audits/${cycle.followup_audit_id}/report?compare=${cycle.baseline_audit_id}`} className={link}>
                Compare the two audits in full
              </Link>
            </p>
          </Panel>
        )}

        {!open && cycle.fix_request && (
          <Panel
            title="The fix"
            description={`The request sent to the builder${cycle.fix_requested_at ? ` ${formatDateTime(cycle.fix_requested_at)}` : ""}, starting from version ${cycle.fix_from_version}.`}
          >
            <p className="max-w-prose text-sm whitespace-pre-line wrap-anywhere">{cycle.fix_request}</p>
          </Panel>
        )}

        {open && (
          <Panel
            title="The fix"
            description={
              isBuilderApp
                ? "The builder made this app, so it can make the fix: it changes only what your request asks, and the result is a new version. Nothing changes until you send it."
                : "Change your code yourself, then replace the source on the application page. Fix pull requests need the GitHub App, which is planned."
            }
          >
            {isBuilderApp && cycle.builder_project_id ? (
              <div className="space-y-4">
                {cycle.fix_requested_at && (
                  <p className="text-sm">
                    Fix requested {formatDateTime(cycle.fix_requested_at)}, starting from version {cycle.fix_from_version}.{" "}
                    {cycle.fix_version ? (
                      <Link href={`/builder/${cycle.builder_project_id}?version=${cycle.fix_version}`} className={link}>
                        See version {cycle.fix_version}
                      </Link>
                    ) : builderBusy ? (
                      "The builder is working on it."
                    ) : (
                      <Link href={`/builder/${cycle.builder_project_id}`} className={link}>
                        The builder made no new version; see why
                      </Link>
                    )}
                  </p>
                )}
                {canEdit && !cycle.followup_audit_id && cycle.builder_state === "ready" && (
                  <FixForm cycleId={cycle.id} initial={cycle.fix_request ?? cycle.suggested_fix ?? ""} />
                )}
              </div>
            ) : (
              <Link href={`/applications/${cycle.application_id}`} className={link}>
                Update the application&apos;s source
              </Link>
            )}
          </Panel>
        )}

        <Panel
          title="Re-audit"
          description="The same audit as before, of the fixed version. Its evidence decides each finding's outcome."
        >
          {cycle.followup_audit_id && (
            <p className="mb-3 text-sm">
              <Link href={`/audits/${cycle.followup_audit_id}`} className={link}>
                The re-audit
              </Link>{" "}
              is {auditStateLabel[cycle.followup_state!].toLowerCase()}.
              {followupStopped && " Start it again when you are ready."}
            </p>
          )}
          {canEdit && canReaudit ? (
            isBuilderApp && !cycle.fix_version ? (
              <p className="text-sm text-muted">Available once the builder has made the fixed version.</p>
            ) : (
              <ReauditButton
                cycleId={cycle.id}
                label={isBuilderApp ? `Re-audit version ${cycle.fix_version}` : "Re-audit the application as it is now"}
              />
            )
          ) : (
            !cycle.followup_audit_id && <p className="text-sm text-muted">Not started.</p>
          )}
        </Panel>

        {canEdit && open && (
          <ConfirmButton
            trigger="Cancel this cycle"
            title="Cancel this improvement cycle?"
            confirmLabel="Cancel cycle"
            method="POST"
            path={`/cycles/${cycle.id}/cancel`}
          >
            No outcomes will be recorded. A version the builder already made, and any audit already started, stay.
          </ConfirmButton>
        )}
      </div>
    </>
  );
}
