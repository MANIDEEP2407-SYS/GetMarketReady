"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Form, Input, Select } from "@/components/form";
import { send } from "@/lib/client";

export function CiTokenForm({ applicationId }: { applicationId: string }) {
  const router = useRouter();
  const [token, setToken] = useState("");
  return (
    <div className="space-y-4">
      <Form
        className="max-w-sm"
        submitLabel="Make a token"
        pendingLabel="Making it…"
        onSubmit={async (data, form) => {
          setToken("");
          const made = await send<{ token: string }>("POST", `/applications/${applicationId}/ci/tokens`, {
            name: data.get("token_name"),
            days: Number(data.get("token_days")),
          });
          setToken(made.token);
          form.reset();
          router.refresh();
        }}
      >
        <Input
          label="Token name"
          name="token_name"
          required
          maxLength={100}
          hint="It can start audits of this application and read their verdicts, nothing else."
        />
        <Select label="Valid for" name="token_days" defaultValue="90">
          <option value="30">30 days</option>
          <option value="90">90 days</option>
          <option value="365">1 year</option>
        </Select>
      </Form>
      <div role="status" className="text-sm">
        {token && (
          <>
            <p>Copy this now and store it as a secret in your CI. It is not shown again.</p>
            <p className="mt-2 rounded-md border border-line-strong p-3 font-mono text-xs wrap-anywhere">{token}</p>
          </>
        )}
      </div>
    </div>
  );
}
