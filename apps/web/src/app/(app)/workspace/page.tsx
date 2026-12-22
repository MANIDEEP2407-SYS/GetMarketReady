import type { Metadata } from "next";

import { PageHeader, Panel } from "@/components/ui";
import { apiGet, getMe } from "@/lib/api";
import { formatBytes, formatDate } from "@/lib/format";
import type { Workspace } from "@/lib/types";

import { InviteForm, MemberActions, Rename, Withdraw } from "./controls";

export const metadata: Metadata = { title: "Workspace" };

const count = (n: number) => n.toLocaleString("en-GB");
const usd = (n: number) => `$${n.toFixed(2)}`;

const usageRows: { key: keyof Workspace["usage"]; label: string; show: (n: number) => string }[] = [
  { key: "audits_today", label: "Audits started today (UTC)", show: count },
  { key: "model_usd_30_days", label: "Language model spending, last 30 days", show: usd },
  { key: "storage_bytes", label: "Uploaded and generated files", show: formatBytes },
  { key: "applications", label: "Applications", show: count },
  { key: "builder_projects", label: "Builder projects", show: count },
  { key: "members", label: "Members", show: count },
];

export default async function WorkspacePage() {
  const [workspace, me] = await Promise.all([apiGet<Workspace>("/workspace"), getMe()]);
  const canManage = me.permissions.includes("manage_members");
  return (
    <>
      <PageHeader title={workspace.name} description={`You are ${workspace.role} here.`} />
      <div className="space-y-6">
        <Panel title="Members">
          <ul className="divide-y divide-line">
            {workspace.members.map((m) => (
              <li
                key={m.user_id}
                className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
              >
                <div className="min-w-0 text-sm">
                  <p className="font-medium wrap-anywhere">
                    {m.display_name}
                    {m.user_id === me.id && " (you)"}
                  </p>
                  <p className="text-muted wrap-anywhere">
                    {m.email}, joined {formatDate(m.joined_at)}
                  </p>
                </div>
                <MemberActions member={m} myRole={workspace.role} isMe={m.user_id === me.id} />
              </li>
            ))}
          </ul>
        </Panel>

        {canManage && (
          <Panel
            title="Invite someone"
            description="Viewers read. Members also edit and run audits. Admins also authorize live testing, delete, and manage members."
          >
            <InviteForm />
            {workspace.invitations.length > 0 && (
              <>
                <h3 className="mt-6 mb-2 text-sm font-semibold">Open invitations</h3>
                <ul className="divide-y divide-line">
                  {workspace.invitations.map((i) => (
                    <li key={i.id} className="flex flex-wrap items-center justify-between gap-3 py-3 last:pb-0">
                      <p className="min-w-0 text-sm wrap-anywhere">
                        {i.email} as {i.role}, until {formatDate(i.expires_at)}
                      </p>
                      <Withdraw id={i.id} email={i.email} />
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Panel>
        )}

        <Panel title="Usage" description="Limits are set by whoever runs this server.">
          <ul className="space-y-4">
            {usageRows.map(({ key, label, show }) => {
              const { used, limit } = workspace.usage[key];
              return (
                <li key={key}>
                  <div className="flex flex-wrap justify-between gap-x-4 text-sm">
                    <span>{label}</span>
                    <span className="text-muted tabular-nums">
                      {show(used)} of {show(limit)}
                    </span>
                  </div>
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded bg-raised" aria-hidden>
                    <div
                      className={used >= limit ? "h-full bg-bad" : "h-full bg-accent"}
                      style={{ width: `${Math.min(100, limit ? (100 * used) / limit : 100)}%` }}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
        </Panel>

        {canManage && (
          <Panel title="Name">
            <Rename name={workspace.name} />
          </Panel>
        )}
      </div>
    </>
  );
}
