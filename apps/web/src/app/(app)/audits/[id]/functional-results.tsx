import { Badge, Panel } from "@/components/ui";
import { plural } from "@/lib/format";
import { requirementLabel, testStatusLabel, testStatusTone } from "@/lib/labels";
import type { RequirementResult, TestResult } from "@/lib/types";

const fileUrl = (auditId: string, result: TestResult, name: string) =>
  `/api/v1/audits/${auditId}/evidence/${result.evidence_id}/files/${name}`;

function Result({ auditId, result }: { auditId: string; result: TestResult }) {
  const failed = result.steps.find((s) => s.status === "failed");
  return (
    <li className="rounded-md border border-line p-4">
      <p className="flex flex-wrap items-center gap-2 text-sm font-medium wrap-anywhere">
        <Badge tone={testStatusTone[result.status]}>{testStatusLabel[result.status]}</Badge>
        {result.kind === "page_load" ? `Page load: ${result.name}` : result.name}
        {result.duration_ms !== null && (
          <span className="text-xs font-normal text-muted">{(result.duration_ms / 1000).toFixed(1)} s</span>
        )}
      </p>
      {result.actual && <p className="mt-2 text-sm">{result.actual}</p>}
      {result.reason && <p className="mt-2 text-sm text-muted">{result.reason}</p>}
      {failed && (
        <p className="mt-2 text-sm">
          Failed at line {failed.line}: <code className="font-mono text-xs">{failed.text}</code>
        </p>
      )}
      {result.steps.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer text-accent">{plural(result.steps.length, "step")}</summary>
          <ol className="mt-2 space-y-1">
            {result.steps.map((step) => (
              <li key={step.line} className="flex items-start gap-2">
                <Badge tone={step.status === "passed" ? "good" : step.status === "failed" ? "bad" : "neutral"}>
                  {step.status === "skipped" ? "Skipped" : step.status === "passed" ? "Passed" : "Failed"}
                </Badge>
                <span className="min-w-0 wrap-anywhere">
                  <code className="font-mono text-xs">{step.text}</code>
                  {step.error && <span className="block text-muted">{step.error}</span>}
                </span>
              </li>
            ))}
          </ol>
        </details>
      )}
      {result.page_errors.length > 0 && (
        <p className="mt-2 text-sm text-muted">
          Uncaught errors in the page: {result.page_errors.slice(0, 3).join("; ")}
        </p>
      )}
      {result.blocked_hosts.length > 0 && (
        <p className="mt-2 text-sm text-muted wrap-anywhere">
          Requests blocked because they left the tested host:{" "}
          {result.blocked_hosts.map((h) => h.split(":")[0]).join(", ")}
        </p>
      )}
      {result.files.length > 0 && (
        <div className="mt-3 space-y-2">
          {result.files.includes("screenshot") && (
            <details>
              <summary className="cursor-pointer text-sm text-accent">Screenshot at the end of the run</summary>
              {/* eslint-disable-next-line @next/next/no-img-element -- a private, per-run image from the API */}
              <img
                src={fileUrl(auditId, result, "screenshot")}
                alt={`The page at the end of "${result.name}"`}
                loading="lazy"
                className="mt-2 max-h-96 rounded-md border border-line"
              />
            </details>
          )}
          {result.files.includes("trace") && (
            <a
              href={fileUrl(auditId, result, "trace")}
              download
              className="inline-block text-sm text-accent underline underline-offset-4"
            >
              Download the Playwright trace
            </a>
          )}
        </div>
      )}
    </li>
  );
}

export function FunctionalResults({
  auditId,
  tests,
  requirements,
}: {
  auditId: string;
  tests: TestResult[];
  requirements: RequirementResult[];
}) {
  const tested = requirements.filter((r) => r.status !== "not_tested").length;
  return (
    <>
      <Panel
        title="Requirements"
        description={
          requirements.length
            ? `${tested} of ${plural(requirements.length, "requirement")} checked by a journey that ran. A requirement counts as passed only when every journey linked to it passed.`
            : "No requirements were stated for this application."
        }
      >
        {requirements.length > 0 && (
          <div tabIndex={0} role="region" aria-labelledby="table-requirements" className="overflow-x-auto">
            <table className="w-full min-w-[36rem] text-left text-sm">
              <caption id="table-requirements" className="sr-only">
                Requirements and what the journeys showed
              </caption>
              <thead className="text-muted">
                <tr className="border-b border-line">
                  <th scope="col" className="py-2 pr-4 font-normal">Requirement</th>
                  <th scope="col" className="py-2 pr-4 font-normal">Kind</th>
                  <th scope="col" className="py-2 font-normal">Result</th>
                </tr>
              </thead>
              <tbody>
                {requirements.map((r) => (
                  <tr key={r.id} className="border-b border-line align-top">
                    <th scope="row" className="py-2 pr-4 font-normal wrap-anywhere">{r.text}</th>
                    <td className="py-2 pr-4 text-muted">{requirementLabel[r.kind]}</td>
                    <td className="py-2">
                      <Badge tone={testStatusTone[r.status]}>{testStatusLabel[r.status]}</Badge>
                      {r.reason && <span className="mt-1 block text-muted">{r.reason}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel
        title="Journeys"
        description="Each run happened in a headless browser that could reach only the tested host. Download a trace to replay every step, with the page and network requests, in Playwright's trace viewer."
      >
        {tests.length ? (
          <ul className="space-y-4">
            {tests.map((t) => (
              <Result key={t.id} auditId={auditId} result={t} />
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">No journeys ran. The coverage list below says why.</p>
        )}
      </Panel>
    </>
  );
}
