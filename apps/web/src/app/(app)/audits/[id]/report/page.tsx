import type { Metadata } from "next";
import Link from "next/link";

import { Badge, ButtonLink, PageHeader, Panel } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import { basisLabel, severityTone, testStatusLabel, testStatusTone, verificationLabel } from "@/lib/labels";
import type { AuditSummary, Comparison, Report } from "@/lib/types";

import { ReadinessPanel } from "../scores";

const load = (id: string) => apiGet<Report>(`/audits/${encodeURIComponent(id)}/report`);

export async function generateMetadata({ params }: PageProps<"/audits/[id]/report">): Promise<Metadata> {
  return { title: `Report: ${(await load((await params).id)).audit.application_name}` };
}

const agentName: Record<string, string> = {
  network: "Network",
  security: "Security",
  functional: "Functional",
  product: "Product",
  chief: "Chief",
};

const effortLabel = { small: "small fix", medium: "medium fix", large: "large fix" } as const;

export default async function ReportPage({ params, searchParams }: PageProps<"/audits/[id]/report">) {
  const { id } = await params;
  const { compare } = await searchParams;
  const report = await load(id);
  const audits = await apiGet<AuditSummary[]>(`/applications/${report.audit.application_id}/audits`);
  const others = audits.filter((a) => a.state === "complete" && a.id !== report.audit.id);
  const compareWith = typeof compare === "string" && others.some((a) => a.id === compare) ? compare : null;
  const comparison = compareWith
    ? await apiGet<Comparison>(`/audits/${report.audit.id}/compare/${encodeURIComponent(compareWith)}`)
    : null;
  const alias = new Map(report.findings.map((f, i) => [f.id, `F${i + 1}`]));
  const disputed = report.findings.filter((f) => f.verification === "disputed").length;
  const base = `/api/v1/audits/${report.audit.id}`;

  return (
    <>
      <PageHeader
        title={`Report: ${report.audit.application_name}`}
        description={
          <>
            Audit started {formatDateTime(report.audit.created_at)}.{" "}
            <Link href={`/audits/${report.audit.id}`} className="text-accent underline underline-offset-4">
              Back to the audit
            </Link>
          </>
        }
      />

      <div className="space-y-6">
        <div className="flex flex-wrap gap-3">
          <ButtonLink href={`${base}/report.pdf`} variant="secondary" prefetch={false}>
            Download PDF
          </ButtonLink>
          <ButtonLink href={`${base}/report?download=true`} variant="secondary" prefetch={false}>
            Download JSON
          </ButtonLink>
        </div>

        {report.readiness && <ReadinessPanel readiness={report.readiness} dimensions={report.dimensions} />}

        <Panel
          title="Summary"
          description={
            report.summary.length ? (
              <>
                <Badge tone="opinion">Model opinion</Badge> Written by a language model from the findings below. Each
                sentence links to the findings it rests on; sentences that cited nothing were discarded.
              </>
            ) : (
              "No summary was written: no language model is configured, or there was nothing to summarise. The findings below are the report."
            )
          }
        >
          {report.summary.length > 0 && (
            <ul className="max-w-prose list-disc space-y-2 pl-5">
              {report.summary.map((claim) => (
                <li key={claim.text}>
                  {claim.text}{" "}
                  <span className="text-sm text-muted">
                    (
                    {claim.finding_ids.map((fid, i) => (
                      <span key={fid}>
                        {i > 0 && ", "}
                        <a href={`#${alias.get(fid)}`} className="text-accent underline underline-offset-4">
                          {alias.get(fid)}
                        </a>
                      </span>
                    ))}
                    )
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel
          title={`Findings (${report.findings.length})`}
          description={`Confirmed findings first, confirmed criticals at the top, then by priority = impact × likelihood × confidence ÷ effort.${disputed ? ` ${plural(disputed, "finding")} disputed: other evidence disagreed and a follow-up did not settle it.` : ""}`}
        >
          {report.findings.length ? (
            <ol className="space-y-4">
              {report.findings.map((f) => {
                const name = alias.get(f.id)!;
                return (
                  <li key={f.id} id={name} className="scroll-mt-20 rounded-md border border-line p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-muted">{name}</span>
                      <Badge>{agentName[f.agent] ?? f.agent}</Badge>
                      <Badge tone={severityTone[f.severity]}>{f.severity}</Badge>
                      <Badge tone={f.verification === "verified" ? "good" : f.verification === "disputed" ? "warn" : "neutral"}>
                        {verificationLabel[f.verification]}
                      </Badge>
                      <Badge tone={f.basis === "model_opinion" ? "opinion" : "neutral"}>{basisLabel[f.basis]}</Badge>
                    </div>
                    <h3 className="mt-2 font-medium">{f.title}</h3>
                    {f.subject && <p className="font-mono text-xs wrap-anywhere text-muted">{f.subject}</p>}
                    <p className="mt-1 text-xs text-muted">
                      Priority {f.priority.value} = impact {f.priority.impact} × likelihood {f.priority.likelihood} ×
                      confidence {f.priority.confidence} ÷ {effortLabel[f.priority.effort]}
                    </p>
                    <p className="mt-2 text-sm">{f.description}</p>
                    <p className="mt-2 text-sm">
                      <span className="text-muted">What to do: </span>
                      {f.recommendation}
                    </p>
                    {f.reconciliation && (
                      <p className="mt-3 rounded-md border border-line bg-raised p-3 text-sm">
                        <span className="font-medium">
                          {f.reconciliation.relation === "contradicts" ? "Contradicted" : "Corroborated"}
                        </span>
                        {f.reconciliation.previous !== f.verification &&
                          ` (was ${verificationLabel[f.reconciliation.previous].toLowerCase()})`}
                        : {f.reconciliation.note}
                      </p>
                    )}
                    <details className="mt-3 text-sm">
                      <summary className="cursor-pointer text-accent">
                        {plural(f.evidence_ids.length + (f.reconciliation?.evidence_ids.length ?? 0), "piece")} of evidence
                      </summary>
                      <ul className="mt-2 space-y-2">
                        {[...f.evidence_ids, ...(f.reconciliation?.evidence_ids ?? [])].map((eid) => {
                          const e = report.evidence[eid];
                          return e ? (
                            <li key={eid} className="wrap-anywhere">
                              <span className="text-muted">{e.tool}: </span>
                              {e.summary}
                              {e.locations[0] && (
                                <code className="block font-mono text-xs text-muted">
                                  {e.locations[0].path}
                                  {e.locations[0].line ? `:${e.locations[0].line}` : ""}
                                </code>
                              )}
                            </li>
                          ) : null;
                        })}
                      </ul>
                    </details>
                  </li>
                );
              })}
            </ol>
          ) : (
            <p className="text-sm text-muted">No findings. The coverage on the audit page shows what was not checked.</p>
          )}
        </Panel>

        {report.requirements.length > 0 && (
          <Panel title="Requirements" description="What the journeys showed for each stated requirement.">
            <ul className="space-y-2 text-sm">
              {report.requirements.map((r) => (
                <li key={r.text} className="flex items-start gap-2">
                  <Badge tone={testStatusTone[r.status]}>{testStatusLabel[r.status]}</Badge>
                  <span className="min-w-0 wrap-anywhere">
                    {r.text}
                    {r.reason && <span className="block text-muted">{r.reason}</span>}
                  </span>
                </li>
              ))}
            </ul>
          </Panel>
        )}

        <Panel
          title="Compare with another audit"
          description="Findings are compared only for agents whose checks were the same in both audits; anything else is shown as a coverage change, not a change in the application. Scores are compared only under the same rules version."
        >
          {others.length ? (
            <form className="flex flex-wrap items-end gap-3" action={`/audits/${report.audit.id}/report`}>
              <label className="text-sm">
                <span className="mb-1 block text-muted">Audit</span>
                <select
                  name="compare"
                  defaultValue={compareWith ?? others[0].id}
                  className="rounded-md border border-line bg-surface px-3 py-2 text-sm"
                >
                  {others.map((a) => (
                    <option key={a.id} value={a.id}>
                      {formatDateTime(a.created_at)}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="submit"
                className="rounded-md border border-line bg-raised px-4 py-2 text-sm font-medium hover:border-line-strong"
              >
                Compare
              </button>
            </form>
          ) : (
            <p className="text-sm text-muted">There is no other completed audit of this application yet.</p>
          )}
          {comparison && <ComparisonView comparison={comparison} />}
        </Panel>
      </div>
    </>
  );
}

function change(value: number | null) {
  if (value === null) return "not comparable";
  return value > 0 ? `+${value}` : `${value}`;
}

function ComparisonView({ comparison: c }: { comparison: Comparison }) {
  return (
    <div className="mt-5 space-y-4 text-sm">
      <p className="text-muted">
        From the audit of {formatDateTime(c.before.created_at)} to the audit of {formatDateTime(c.after.created_at)}.
        {!c.same_rules_version && " The scoring rules differ, so scores are not compared."}
      </p>
      <div tabIndex={0} role="region" aria-labelledby="table-score-changes" className="overflow-x-auto">
        <table className="w-full min-w-[28rem] text-left">
          <caption id="table-score-changes" className="sr-only">Score changes</caption>
          <thead className="text-muted">
            <tr className="border-b border-line">
              <th scope="col" className="py-2 pr-4 font-normal">Score</th>
              <th scope="col" className="py-2 pr-4 font-normal">Before</th>
              <th scope="col" className="py-2 pr-4 font-normal">After</th>
              <th scope="col" className="py-2 font-normal">Change</th>
            </tr>
          </thead>
          <tbody>
            {[{ dimension: "readiness", ...c.readiness }, ...c.dimensions].map((d) => (
              <tr key={d.dimension} className="border-b border-line">
                <th scope="row" className="py-2 pr-4 font-normal capitalize">{d.dimension}</th>
                <td className="py-2 pr-4">{d.before ?? "—"}</td>
                <td className="py-2 pr-4">{d.after ?? "—"}</td>
                <td className="py-2">{change(d.change)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        {plural(c.new.length, "new finding")}, {plural(c.resolved.length, "resolved finding")}, {c.unchanged} unchanged.
      </p>
      {[
        ["New", c.new],
        ["Resolved", c.resolved],
      ].map(([label, list]) =>
        (list as Comparison["new"]).length ? (
          <div key={label as string}>
            <h3 className="font-medium">{label as string}</h3>
            <ul className="mt-1 list-disc pl-5">
              {(list as Comparison["new"]).map((f) => (
                <li key={f.id}>
                  {f.title} <span className="text-muted">({f.severity}, {f.agent})</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
      {c.coverage_changes.length > 0 && (
        <div>
          <h3 className="font-medium">Coverage changes</h3>
          <p className="text-muted">These agents did not check the same things in both audits, so their differences may come from coverage, not from the application.</p>
          <ul className="mt-2 space-y-2">
            {c.coverage_changes.map((x) => (
              <li key={x.agent} className="rounded-md border border-line p-3">
                <p className="font-medium capitalize">{x.agent}</p>
                {!x.ran_before && <p className="text-muted">Did not complete in the earlier audit.</p>}
                {!x.ran_after && <p className="text-muted">Did not complete in the later audit.</p>}
                {x.only_before.length > 0 && <p className="wrap-anywhere">Checked only before: {x.only_before.join("; ")}</p>}
                {x.only_after.length > 0 && <p className="wrap-anywhere">Checked only after: {x.only_after.join("; ")}</p>}
                {x.unread_before.length > 0 && (
                  <p className="wrap-anywhere">Not readable in the earlier audit: {x.unread_before.join("; ")}</p>
                )}
                {x.unread_after.length > 0 && (
                  <p className="wrap-anywhere">Not readable in the later audit: {x.unread_after.join("; ")}</p>
                )}
                {(x.findings_only_before.length > 0 || x.findings_only_after.length > 0) && (
                  <p className="text-muted">
                    {plural(x.findings_only_before.length, "finding")} only before,{" "}
                    {plural(x.findings_only_after.length, "finding")} only after.
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
