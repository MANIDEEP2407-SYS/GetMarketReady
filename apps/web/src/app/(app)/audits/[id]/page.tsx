import type { Metadata } from "next";
import Link from "next/link";

import { EvidenceDetails } from "@/components/evidence";
import { Badge, ButtonLink, PageHeader, Panel } from "@/components/ui";
import { apiGet, getCapabilities, getMe } from "@/lib/api";
import { formatDateTime, plural } from "@/lib/format";
import { basisLabel, edgeKindLabel, severityTone, verificationLabel } from "@/lib/labels";
import type {
  ArchitectureMap,
  AuditDetail,
  ComponentKind,
  FeatureAssessment,
  Finding,
  PageMeasurement,
  RequirementResult,
  TestResult,
} from "@/lib/types";

import { ArchitectureMapView } from "./architecture-map";
import { FunctionalResults } from "./functional-results";
import { AuditLive } from "./live";
import { ProductResults } from "./product-results";
import { ReadinessPanel } from "./scores";

const load = (id: string) => apiGet<AuditDetail>(`/audits/${encodeURIComponent(id)}`);

export async function generateMetadata({ params }: PageProps<"/audits/[id]">): Promise<Metadata> {
  return { title: `Audit of ${(await load((await params).id)).application_name}` };
}

const KIND_ORDER: ComponentKind[] = ["page", "service", "endpoint", "datastore", "external"];
const KIND_HEADING: Record<ComponentKind, string> = {
  page: "Pages",
  service: "Services",
  endpoint: "Endpoints",
  datastore: "Datastores",
  external: "Third parties",
};

const agentInfo = {
  network: {
    name: "Network and infrastructure",
    short: "Network",
    summary: "Static map of how the application communicates, from its source code.",
  },
  security: {
    name: "Security",
    short: "Security",
    summary:
      "Security rules over the source, committed secrets, known-vulnerable dependencies, and passive checks of authorized, verified hosts.",
  },
  functional: {
    name: "Functional",
    short: "Functional",
    summary: "Your approved journeys, run in a headless browser on authorized, verified hosts.",
  },
  product: {
    name: "User and product",
    short: "Product",
    summary:
      "Measured accessibility rules, load timing and phone layout on authorized, verified hosts, plus a language model's heuristic review and feature judgements, labelled as opinions.",
  },
  chief: {
    name: "Chief",
    short: "Chief",
    summary:
      "Compares the other agents' findings, runs one read-only follow-up where they disagree, marks unsettled findings disputed, and scores each dimension with versioned rules.",
  },
} as const;

const AGENTS = ["network", "security", "functional", "product", "chief"] as const;

export default async function AuditPage({ params }: PageProps<"/audits/[id]">) {
  const { id } = await params;
  const [me, audit, capabilities] = await Promise.all([getMe(), load(id), getCapabilities()]);
  const complete = audit.state === "complete";
  const [map, findings, tests, requirements, pages, features] = complete
    ? await Promise.all([
        apiGet<ArchitectureMap>(`/audits/${audit.id}/map`),
        apiGet<Finding[]>(`/audits/${audit.id}/findings`),
        apiGet<TestResult[]>(`/audits/${audit.id}/tests`),
        apiGet<RequirementResult[]>(`/audits/${audit.id}/requirements`),
        apiGet<PageMeasurement[]>(`/audits/${audit.id}/pages`),
        apiGet<FeatureAssessment[]>(`/audits/${audit.id}/features`),
      ])
    : [null, null, null, null, null, null];
  const run = audit.runs.find((r) => r.agent === "network");
  const ran = new Set(audit.runs.map((r) => `agent.${r.agent}`));
  const notRun = (capabilities ?? []).filter(
    (c) => /^agent\.[a-z]+$/.test(c.id) && !ran.has(c.id) && c.status === "planned",
  );
  const names = new Map(map?.components.map((c) => [c.id, c.name]));

  return (
    <>
      <PageHeader
        title={`Audit of ${audit.application_name}`}
        description={
          <>
            Started {formatDateTime(audit.created_at)}.{" "}
            <Link href={`/applications/${audit.application_id}`} className="text-accent underline underline-offset-4">
              Back to the application
            </Link>
          </>
        }
      />

      <div className="space-y-6">
        <AuditLive key={audit.state} initial={audit} canCancel={me.permissions.includes("edit")} />

        <Panel
          title="Agents"
          description="This version runs four agents, then the Chief agent reconciles and scores their results. A dimension that was not checked has no result, which is not the same as a clean result."
        >
          <ul className="grid gap-3 sm:grid-cols-2">
            {AGENTS.map((agent) => {
              const agentRun = audit.runs.find((r) => r.agent === agent);
              return (
                <li key={agent} className="rounded-md border border-line p-3">
                  <p className="flex items-center gap-2 text-sm font-medium">
                    {agentInfo[agent].name}{" "}
                    <Badge tone={agentRun?.state === "complete" ? "good" : "neutral"}>{agentRun?.state ?? "waiting"}</Badge>
                  </p>
                  <p className="mt-1 text-sm text-muted">{agentInfo[agent].summary}</p>
                </li>
              );
            })}
            {notRun.map((c) => (
              <li key={c.id} className="rounded-md border border-dashed border-line p-3">
                <p className="flex items-center gap-2 text-sm font-medium">
                  {c.name} <Badge>Not run</Badge>
                </p>
                <p className="mt-1 text-sm text-muted">Planned for milestone {c.milestone}.</p>
              </li>
            ))}
          </ul>
        </Panel>

        {complete && audit.scores && (
          <ReadinessPanel
            readiness={audit.scores.readiness}
            dimensions={audit.scores.dimensions}
            footer={
              <div className="flex flex-wrap gap-2">
                <ButtonLink href={`/audits/${audit.id}/report`} variant="secondary">
                  Open the report
                </ButtonLink>
                {me.permissions.includes("edit") && audit.trigger !== "ci" && (
                  <ButtonLink href={`/audits/${audit.id}/improve`} variant="secondary">
                    Choose findings to fix
                  </ButtonLink>
                )}
              </div>
            }
          />
        )}

        {complete && map && findings && run && (
          <>
            {run.interpretation && (
              <Panel title="Summary" description="Written by a language model from the map below. It is not evidence.">
                <p className="max-w-prose">{run.interpretation.summary}</p>
              </Panel>
            )}

            <Panel
              title="Architecture map"
              description={`${plural(audit.counts.components, "component")} and ${plural(audit.counts.connections, "connection")}, each linked to the source lines that show it.`}
            >
              {map.components.length ? (
                <ArchitectureMapView map={map} descriptions={run.interpretation?.components ?? {}} />
              ) : (
                <p className="text-sm text-muted">
                  Nothing was mapped. The coverage list below says what was and was not examined.
                </p>
              )}
            </Panel>

            {map.components.length > 0 && (
              <Panel title="Components and connections" description="The same information as the map, as tables.">
                {KIND_ORDER.filter((kind) => map.components.some((c) => c.kind === kind)).map((kind) => (
                  <div key={kind} tabIndex={0} role="region" aria-labelledby={`table-${kind}`} className="mb-6 overflow-x-auto">
                    <table className="w-full min-w-[36rem] text-left text-sm">
                      <caption id={`table-${kind}`} className="mb-2 text-left font-medium">
                        {KIND_HEADING[kind]}
                      </caption>
                      <thead className="text-muted">
                        <tr className="border-b border-line">
                          <th scope="col" className="py-2 pr-4 font-normal">Name</th>
                          <th scope="col" className="py-2 pr-4 font-normal">Service</th>
                          <th scope="col" className="py-2 font-normal">Evidence</th>
                        </tr>
                      </thead>
                      <tbody>
                        {map.components
                          .filter((c) => c.kind === kind)
                          .map((c) => (
                            <tr key={c.id} className="border-b border-line align-top">
                              <th scope="row" className="py-2 pr-4 font-mono text-xs font-normal wrap-anywhere">{c.name}</th>
                              <td className="py-2 pr-4 text-muted">{c.kind === "service" ? "—" : (c.service ?? "—")}</td>
                              <td className="py-2">
                                <details>
                                  <summary className="cursor-pointer text-accent">
                                    {map.evidence[c.evidence_id]?.locations[0]?.path}:{map.evidence[c.evidence_id]?.locations[0]?.line}
                                  </summary>
                                  <div className="mt-2"><EvidenceDetails evidence={map.evidence[c.evidence_id]} /></div>
                                </details>
                              </td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                  </div>
                ))}
                {map.edges.length > 0 && (
                  <div tabIndex={0} role="region" aria-labelledby="table-edges" className="overflow-x-auto">
                    <table className="w-full min-w-[36rem] text-left text-sm">
                      <caption id="table-edges" className="mb-2 text-left font-medium">Connections</caption>
                      <thead className="text-muted">
                        <tr className="border-b border-line">
                          <th scope="col" className="py-2 pr-4 font-normal">From</th>
                          <th scope="col" className="py-2 pr-4 font-normal">To</th>
                          <th scope="col" className="py-2 font-normal">Evidence</th>
                        </tr>
                      </thead>
                      <tbody>
                        {map.edges.map((e) => (
                          <tr key={e.id} className="border-b border-line align-top">
                            <td className="py-2 pr-4 font-mono text-xs wrap-anywhere">{names.get(e.source_id)}</td>
                            <td className="py-2 pr-4 font-mono text-xs wrap-anywhere">
                              <span className="font-sans text-muted">{edgeKindLabel[e.kind]} </span>
                              {names.get(e.target_id)}
                            </td>
                            <td className="py-2">
                              <details>
                                <summary className="cursor-pointer text-accent">
                                  {plural(map.evidence[e.evidence_id]?.locations.length ?? 0, "location")}
                                </summary>
                                <div className="mt-2"><EvidenceDetails evidence={map.evidence[e.evidence_id]} /></div>
                              </details>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Panel>
            )}

            <Panel
              title="Findings"
              description="Ordered with confirmed findings first. Unconfirmed ones are possibilities to check, not results. Each finding says what it rests on: a measurement, the source code, or a language model's opinion."
            >
              {findings.length ? (
                <ul className="space-y-4">
                  {findings.map((f) => (
                    <li key={f.id} id={`finding-${f.id}`} className="scroll-mt-20 rounded-md border border-line p-4">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge>{agentInfo[f.agent as keyof typeof agentInfo]?.short ?? f.agent}</Badge>
                        <Badge tone={severityTone[f.severity]}>{f.severity}</Badge>
                        <Badge tone={f.verification === "verified" ? "good" : f.verification === "disputed" ? "warn" : "neutral"}>
                          {verificationLabel[f.verification]}
                        </Badge>
                        <Badge tone={f.basis === "model_opinion" ? "opinion" : "neutral"}>{basisLabel[f.basis]}</Badge>
                        <span className="text-xs text-muted">
                          confidence {Math.round(f.confidence * 100)}%
                          {f.basis !== "model_opinion" &&
                            ` · ${f.observation === "runtime" ? "observed on the live site" : "read from the source"}`}
                        </span>
                      </div>
                      <h3 className="mt-2 font-medium">{f.title}</h3>
                      {(f.component_id || f.subject) && (
                        <p className="font-mono text-xs wrap-anywhere text-muted">
                          {f.component_id ? names.get(f.component_id) : f.subject}
                        </p>
                      )}
                      <p className="mt-2 text-sm">{f.description}</p>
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
                      <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
                        <div>
                          <dt className="text-muted">Why it matters</dt>
                          <dd>{f.impact}</dd>
                        </div>
                        <div>
                          <dt className="text-muted">What to do</dt>
                          <dd>{f.recommendation}</dd>
                        </div>
                      </dl>
                      <details className="mt-3">
                        <summary className="cursor-pointer text-sm text-accent">Evidence</summary>
                        <div className="mt-2 space-y-3">
                          {f.evidence.map((e) => (
                            <EvidenceDetails key={e.id} evidence={e} />
                          ))}
                        </div>
                      </details>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">
                  The four agents recorded no findings. The coverage list below shows what they did not check.
                </p>
              )}
            </Panel>

            {tests && requirements && (
              <FunctionalResults auditId={audit.id} tests={tests} requirements={requirements} />
            )}

            {pages && features && (
              <ProductResults
                auditId={audit.id}
                pages={pages}
                features={features}
                canEdit={me.permissions.includes("edit")}
              />
            )}

            <Panel title="Coverage" description="What this audit examined, and what it did not.">
              {audit.runs.map((agentRun) => (
                <section key={agentRun.id} className="not-first:mt-6">
                  <h3 className="mb-2 text-sm font-semibold">
                    {agentInfo[agentRun.agent as keyof typeof agentInfo]?.name ?? agentRun.agent}
                  </h3>
                  <ul className="space-y-2 text-sm">
                    {agentRun.coverage.map((c, index) => (
                      <li key={index} className="flex items-start gap-2">
                        <Badge tone={c.performed ? "good" : "neutral"}>{c.performed ? "Checked" : "Not checked"}</Badge>
                        <span className="min-w-0 wrap-anywhere">
                          {c.check}
                          {c.reason && <span className="block text-muted">{c.reason}</span>}
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
              {audit.profile?.sources.map((s) => (
                <p key={s.source} className="mt-4 border-t border-line pt-4 text-sm text-muted">
                  {s.source}
                  {s.commit_sha ? ` at commit ${s.commit_sha.slice(0, 12)}` : ""}: read {s.files.files_read} of{" "}
                  {plural(s.files.files_total, "file")}
                  {s.services.length > 0 &&
                    `; services ${s.services.map((x) => `${x.name}${x.frameworks.length ? ` (${x.frameworks.join(", ")})` : ""}`).join(", ")}`}
                  . Archive SHA-256 <span className="font-mono break-all">{s.archive_sha256}</span>
                </p>
              ))}
              {audit.counts.model_calls > 0 && (
                <p className="mt-4 text-sm text-muted">
                  {plural(audit.counts.model_calls, "language model call")}, about ${audit.counts.model_cost_usd.toFixed(4)}.
                </p>
              )}
            </Panel>
          </>
        )}
      </div>
    </>
  );
}
