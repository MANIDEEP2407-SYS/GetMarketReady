import { Badge, Panel } from "@/components/ui";
import { plural } from "@/lib/format";
import type { DimensionScore, Readiness } from "@/lib/types";

export const dimensionName: Record<DimensionScore["dimension"], string> = {
  security: "Security",
  functional: "Functional",
  product: "User and product",
  network: "Network",
};

const ORDER: DimensionScore["dimension"][] = ["security", "functional", "product", "network"];

export function ReadinessPanel({
  readiness,
  dimensions,
  footer,
}: {
  readiness: Readiness;
  dimensions: DimensionScore[];
  footer?: React.ReactNode;
}) {
  const sorted = [...dimensions].sort((a, b) => ORDER.indexOf(a.dimension) - ORDER.indexOf(b.dimension));
  return (
    <Panel
      title="Readiness"
      description={`Scored with rules version ${readiness.rules_version}. Only confirmed findings lower a score; a dimension with too little coverage has no score rather than a guess.`}
    >
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <p className="text-sm text-muted">
          <span className="block text-5xl font-semibold tracking-tight text-ink tabular-nums">
            {readiness.value === null ? "—" : readiness.value}
          </span>
          {readiness.value === null ? "Not scored" : "out of 100"}
        </p>
        <div className="flex flex-wrap gap-2 pb-1">
          {readiness.provisional && <Badge tone="warn">Provisional</Badge>}
          {readiness.caps.length > 0 && <Badge tone="bad">Capped</Badge>}
        </div>
      </div>
      {(readiness.withheld_reason || readiness.caps.length > 0) && (
        <ul className="mt-3 space-y-1 text-sm">
          {readiness.caps.map((cap) => (
            <li key={cap} className="text-bad">{cap}</li>
          ))}
          {readiness.withheld_reason && <li className="text-muted">{readiness.withheld_reason}</li>}
        </ul>
      )}
      <ul className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {sorted.map((d) => (
          <li key={d.dimension} className="rounded-md border border-line p-3">
            <p className="text-sm font-medium">{dimensionName[d.dimension]}</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums">
              {d.value === null ? <span className="text-base font-normal text-muted">Not scored</span> : d.value}
            </p>
            <div className="mt-2">
              <meter
                min={0}
                max={1}
                low={0.4}
                optimum={1}
                value={d.coverage}
                className="h-1.5 w-full"
                aria-label={`${Math.round(d.coverage * 100)}% of checks ran`}
              />
              <p className="text-xs text-muted">{Math.round(d.coverage * 100)}% of checks ran</p>
            </div>
            {d.withheld_reason && <p className="mt-2 text-xs text-muted">{d.withheld_reason}</p>}
            {d.deductions.length > 0 && (
              <details className="mt-2 text-xs">
                <summary className="cursor-pointer text-accent">{plural(d.deductions.length, "deduction")}</summary>
                <ul className="mt-1 space-y-0.5">
                  {d.deductions.map((x) => (
                    <li key={x.finding_id} className="wrap-anywhere">
                      −{x.points} · {x.reason}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </li>
        ))}
      </ul>
      {footer && <div className="mt-4">{footer}</div>}
    </Panel>
  );
}
