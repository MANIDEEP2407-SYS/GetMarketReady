import { Badge, Panel } from "@/components/ui";
import { plural } from "@/lib/format";
import { featureClassLabel } from "@/lib/labels";
import type { FeatureAssessment, PageMeasurement, PageTiming } from "@/lib/types";

import { FeatureDecision } from "./feature-decision";

const fileUrl = (auditId: string, page: PageMeasurement, name: string) =>
  `/api/v1/audits/${auditId}/evidence/${page.evidence_id}/files/${name}`;

const ms = (value: number | null | undefined) => (value === null || value === undefined ? "—" : `${value} ms`);
const kb = (value: number | undefined) => (value === undefined ? "—" : `${Math.round(value / 1024)} KB`);

const impactTone = { critical: "bad", serious: "bad", moderate: "warn", minor: "neutral" } as const;

function Metrics({ label, timing }: { label: string; timing: Partial<PageTiming> }) {
  return (
    <tr className="border-b border-line">
      <th scope="row" className="py-2 pr-4 font-normal">{label}</th>
      <td className="py-2 pr-4">{ms(timing.ttfb_ms)}</td>
      <td className="py-2 pr-4">{ms(timing.lcp_ms)}</td>
      <td className="py-2 pr-4">{timing.cls ?? "—"}</td>
      <td className="py-2 pr-4">{timing.requests ?? "—"}, {kb(timing.bytes)}</td>
      <td className="py-2">{timing.overflow_px ? `${timing.overflow_px} px too wide` : "fits"}</td>
    </tr>
  );
}

function Page({ auditId, page }: { auditId: string; page: PageMeasurement }) {
  const address = page.final_url ?? page.url;
  return (
    <li className="rounded-md border border-line p-4">
      <p className="flex flex-wrap items-center gap-2 text-sm font-medium wrap-anywhere">
        <Badge tone={page.status === "measured" ? "good" : "warn"}>
          {page.status === "measured" ? "Measured" : "Not measured"}
        </Badge>
        <span className="font-mono text-xs">{address}</span>
        {page.http_status !== null && <span className="text-xs font-normal text-muted">HTTP {page.http_status}</span>}
      </p>
      {page.reason && <p className="mt-2 text-sm text-muted">{page.reason}</p>}
      {page.status === "measured" && (
        <>
          <div tabIndex={0} role="region" aria-label={`Timing for ${address}`} className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[36rem] text-left text-sm">
              <thead className="text-muted">
                <tr className="border-b border-line">
                  <th scope="col" className="py-2 pr-4 font-normal">Viewport</th>
                  <th scope="col" className="py-2 pr-4 font-normal">First byte</th>
                  <th scope="col" className="py-2 pr-4 font-normal">Largest paint</th>
                  <th scope="col" className="py-2 pr-4 font-normal">Layout shift</th>
                  <th scope="col" className="py-2 pr-4 font-normal">Requests</th>
                  <th scope="col" className="py-2 font-normal">Width</th>
                </tr>
              </thead>
              <tbody>
                <Metrics label="Desktop, 1280 px" timing={page.desktop} />
                <Metrics label="Phone, 375 px" timing={page.mobile} />
              </tbody>
            </table>
          </div>
          {!page.mobile.viewport_meta && (
            <p className="mt-2 text-sm text-muted">No mobile viewport tag: phones render the page at desktop width.</p>
          )}
          <h4 className="mt-4 text-sm font-medium">
            {page.violations.length
              ? `${plural(page.violations.length, "accessibility rule")} failed`
              : "No automated accessibility rule failed"}
          </h4>
          {page.violations.length > 0 && (
            <ul className="mt-2 space-y-2 text-sm">
              {page.violations.map((v) => (
                <li key={v.id} className="flex items-start gap-2">
                  <Badge tone={v.impact ? impactTone[v.impact] : "neutral"}>{v.impact ?? "unknown"}</Badge>
                  <span className="min-w-0 wrap-anywhere">
                    {v.help} <span className="text-muted">({plural(v.count, "element")}, rule {v.id})</span>
                    {v.nodes[0] && <code className="block font-mono text-xs text-muted">{v.nodes[0].target}</code>}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {page.files.length > 0 && (
            <details className="mt-3">
              <summary className="cursor-pointer text-sm text-accent">Screenshots</summary>
              <div className="mt-2 flex flex-wrap items-start gap-3">
                {page.files.includes("screenshot") && (
                  // eslint-disable-next-line @next/next/no-img-element -- a private, per-audit image from the API
                  <img
                    src={fileUrl(auditId, page, "screenshot")}
                    alt={`${address} at desktop width`}
                    loading="lazy"
                    className="max-h-80 rounded-md border border-line"
                  />
                )}
                {page.files.includes("mobile") && (
                  // eslint-disable-next-line @next/next/no-img-element -- a private, per-audit image from the API
                  <img
                    src={fileUrl(auditId, page, "mobile")}
                    alt={`${address} at phone width`}
                    loading="lazy"
                    className="max-h-80 rounded-md border border-line"
                  />
                )}
              </div>
            </details>
          )}
        </>
      )}
    </li>
  );
}

export function ProductResults({
  auditId,
  pages,
  features,
  canEdit,
}: {
  auditId: string;
  pages: PageMeasurement[];
  features: FeatureAssessment[];
  canEdit: boolean;
}) {
  const waiting = features.filter((f) => f.needs_user_confirmation && !f.decision).length;
  return (
    <>
      <Panel
        title="Page measurements"
        description="Measured in a headless browser on authorized, verified hosts: one load at desktop and phone width, with axe-core's automated accessibility rules. Automated rules catch only part of WCAG; keyboard and screen reader use still need a person."
      >
        {pages.length ? (
          <ul className="space-y-4">
            {pages.map((p) => (
              <Page key={p.id} auditId={auditId} page={p} />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">No page was measured. The coverage list below says why.</p>
        )}
      </Panel>

      {features.length > 0 && (
        <Panel
          title="Feature value"
          description={
            <>
              <Badge tone="opinion">Model opinion</Badge> A language model&apos;s judgement of each stated feature,
              with its certainty capped at 60%. Nothing is removed or changed: every suggestion that a feature may not
              be needed waits for your decision.
              {waiting > 0 && ` ${plural(waiting, "feature")} need${waiting === 1 ? "s" : ""} your decision.`}
            </>
          }
        >
          <ul className="space-y-4">
            {features.map((f) => (
              <li key={f.id} className="rounded-md border border-line p-4">
                <p className="flex flex-wrap items-center gap-2 text-sm font-medium wrap-anywhere">
                  <Badge tone="opinion">{featureClassLabel[f.classification]}</Badge>
                  {f.feature}
                  <span className="text-xs font-normal text-muted">certainty {Math.round(f.certainty * 100)}%</span>
                </p>
                <p className="mt-2 text-sm">{f.rationale}</p>
                {f.question && <p className="mt-2 text-sm font-medium">{f.question}</p>}
                {f.needs_user_confirmation && (
                  <FeatureDecision auditId={auditId} feature={f} canEdit={canEdit} />
                )}
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </>
  );
}
