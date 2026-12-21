import type { Metadata } from "next";

import { Badge, PageHeader, Panel } from "@/components/ui";
import { apiGet } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { Account } from "@/lib/types";

import { ChangePassword, EndOthers, EndSession, ResendVerification, TwoStep } from "./controls";

export const metadata: Metadata = { title: "Account" };

export default async function AccountPage() {
  const account = await apiGet<Account>("/auth/account");
  return (
    <>
      <PageHeader title="Account" description={account.email} />
      <div className="space-y-6">
        <Panel title="Email address">
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone={account.email_verified ? "good" : "warn"}>
              {account.email_verified ? "Confirmed" : "Not confirmed"}
            </Badge>
            <span className="wrap-anywhere">{account.email}</span>
          </p>
          {!account.email_verified &&
            (account.mail_available ? (
              <ResendVerification />
            ) : (
              <p className="mt-3 text-sm text-muted">This server is not set up to send mail.</p>
            ))}
        </Panel>

        <Panel title="Password" description="Changing it signs out every other device.">
          <ChangePassword />
        </Panel>

        <Panel
          title="Two-step sign-in"
          description="Asks for a code from an authenticator app after your password."
        >
          <TwoStep
            available={account.mfa_available}
            enabled={account.mfa_enabled}
            codesLeft={account.recovery_codes_left}
          />
        </Panel>

        <Panel
          title="Signed-in devices"
          description="End any you do not recognise, then change your password."
          actions={account.sessions.length > 1 && <EndOthers />}
        >
          <ul className="divide-y divide-line">
            {account.sessions.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
                <div className="min-w-0 text-sm">
                  <p className="wrap-anywhere">{s.user_agent ?? "Unknown browser"}</p>
                  <p className="text-muted">
                    From {s.ip ?? "an unknown address"}, signed in {formatDateTime(s.created_at)}
                  </p>
                </div>
                {s.current ? <Badge tone="good">This device</Badge> : <EndSession id={s.id} />}
              </li>
            ))}
          </ul>
        </Panel>
      </div>
    </>
  );
}
