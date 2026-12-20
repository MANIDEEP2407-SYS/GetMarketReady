"use client";

import { useRouter } from "next/navigation";

import { Checkbox, Form, Select } from "@/components/form";
import { send } from "@/lib/client";

export function AuthorizeForm({
  applicationId,
  hosts,
  statement,
}: {
  applicationId: string;
  hosts: string[];
  statement: { version: string; text: string };
}) {
  const router = useRouter();
  return (
    <Form
      submitLabel="Authorize testing"
      pendingLabel="Saving…"
      onSubmit={async (data) => {
        await send("POST", `/applications/${applicationId}/authorizations`, {
          target_host: data.get("target_host"),
          valid_days: Number(data.get("valid_days")),
          statement_version: statement.version,
          accepted: data.get("accepted") === "on",
        });
        router.refresh();
      }}
    >
      <div className="grid gap-5 sm:grid-cols-2">
        <Select label="Host" name="target_host">
          {hosts.map((host) => (
            <option key={host}>{host}</option>
          ))}
        </Select>
        <Select label="Valid for" name="valid_days" defaultValue="30">
          <option value="7">7 days</option>
          <option value="30">30 days</option>
          <option value="90">90 days</option>
        </Select>
      </div>
      <Checkbox label={statement.text} name="accepted" required />
    </Form>
  );
}
