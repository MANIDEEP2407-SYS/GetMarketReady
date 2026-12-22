import type { Evidence } from "@/lib/types";

const methodLabel = {
  static_analysis: "Read from source code",
  runtime_observation: "Observed at runtime",
  test_execution: "Test execution",
  model_inference: "Model inference",
} as const;

/** The lines of code (or other artefacts) that support a claim. */
export function EvidenceDetails({ evidence }: { evidence: Evidence | undefined }) {
  if (!evidence) return <p className="text-sm text-bad">The evidence for this item is missing.</p>;
  return (
    <div className="space-y-2">
      <p className="text-xs text-muted">
        {methodLabel[evidence.method]} by {evidence.tool} {evidence.tool_version}
      </p>
      <ul className="space-y-2">
        {evidence.locations.map((at) => (
          <li key={`${at.source}:${at.path}:${at.line}`} className="min-w-0">
            <p className="font-mono text-xs wrap-anywhere text-accent">
              {at.line > 0 ? `${at.path}:${at.line}` : at.path}
            </p>
            {at.excerpt && (
              <pre className="mt-1 overflow-x-auto rounded border border-line bg-ground px-2 py-1 font-mono text-xs text-ink">
                <code>{at.excerpt}</code>
              </pre>
            )}
          </li>
        ))}
      </ul>
      {evidence.locations.length === 0 && <p className="text-sm">{evidence.summary}</p>}
    </div>
  );
}
