import type { Metadata } from "next";
import Link from "next/link";

import { PageHeader, Panel } from "@/components/ui";
import { apiGet } from "@/lib/api";
import type { AuditDetail, Finding } from "@/lib/types";

import { ChooseFindings } from "./choose";

export const metadata: Metadata = { title: "Choose findings to fix" };

export default async function Improve({ params }: PageProps<"/audits/[id]/improve">) {
  const { id } = await params;
  const audit = await apiGet<AuditDetail>(`/audits/${encodeURIComponent(id)}`);
  const findings =
    audit.state === "complete"
      ? (await apiGet<Finding[]>(`/audits/${audit.id}/findings`)).filter((f) => f.verification !== "refuted")
      : [];
  return (
    <>
      <PageHeader
        title="Choose findings to fix"
        description={
          <>
            From the{" "}
            <Link href={`/audits/${audit.id}`} className="text-accent underline underline-offset-4">
              audit of {audit.application_name}
            </Link>
            . After the fix, a re-audit decides for each one whether it is resolved, using only that audit&apos;s
            evidence.
          </>
        }
      />
      <Panel
        title="Findings"
        description="A finding that rests only on a language model's opinion cannot be re-checked by an audit, so it cannot be chosen; decide on it yourself."
      >
        {audit.state !== "complete" ? (
          <p className="text-sm text-muted">Findings can be chosen once the audit completes.</p>
        ) : (
          <ChooseFindings applicationId={audit.application_id} auditId={audit.id} findings={findings} />
        )}
      </Panel>
    </>
  );
}
