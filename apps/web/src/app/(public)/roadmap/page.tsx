import type { Metadata } from "next";

import { CapabilityStatus } from "@/components/capability-status";
import { getCapabilities } from "@/lib/api";
import type { Capability } from "@/lib/types";

export const metadata: Metadata = { title: "Roadmap" };

const areas: [Capability["area"], string][] = [
  ["platform", "Platform"],
  ["audit", "Audits"],
  ["git", "Git integration"],
  ["builder", "Application builder"],
];

export default async function Roadmap() {
  const capabilities = await getCapabilities();
  return (
    <div className="max-w-3xl pt-12">
      <h1 className="text-3xl font-semibold tracking-tight">Roadmap</h1>
      <p className="mt-3 text-muted">
        What works today and what is still planned. This list comes from the running service.
      </p>
      {!capabilities && (
        <p role="alert" className="mt-8 text-warn">
          The service could not be reached, so the current status is unknown. Reload to try again.
        </p>
      )}
      {capabilities &&
        areas.map(([area, title]) => (
          <section key={area} id={area} className="mt-12 scroll-mt-8">
            <h2 className="text-lg font-semibold">{title}</h2>
            <ul className="mt-3 divide-y divide-line border-y border-line">
              {capabilities
                .filter((c) => c.area === area)
                .sort((a, b) => a.milestone - b.milestone)
                .map((c) => (
                  <li key={c.id} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-4">
                    <div>
                      <h3 className="font-medium">{c.name}</h3>
                      <p className="text-sm text-muted">{c.summary}</p>
                    </div>
                    <CapabilityStatus capability={c} />
                  </li>
                ))}
            </ul>
          </section>
        ))}
    </div>
  );
}
