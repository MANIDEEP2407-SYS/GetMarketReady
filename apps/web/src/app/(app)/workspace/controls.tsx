"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmButton } from "@/components/confirm";
import { Form, Input, Select } from "@/components/form";
import { ApiError, send } from "@/lib/client";
import type { Role, Workspace } from "@/lib/types";

const RANK: Record<Role, number> = { viewer: 0, member: 1, admin: 2, owner: 3 };
const ROLES: Role[] = ["viewer", "member", "admin", "owner"];

export function InviteForm() {
  const router = useRouter();
  const [sent, setSent] = useState<{ email: string; link: string | null } | null>(null);
  return (
    <div className="max-w-sm space-y-4">
      <Form
        submitLabel="Invite"
        pendingLabel="Inviting…"
        onSubmit={async (data, form) => {
          setSent(null);
          setSent(await send("POST", "/workspace/invitations", Object.fromEntries(data)));
          form.reset();
          router.refresh();
        }}
      >
        <Input label="Email" name="email" type="email" autoComplete="off" required maxLength={254} />
        <Select label="Role" name="role" defaultValue="member">
          <option value="viewer">Viewer</option>
          <option value="member">Member</option>
          <option value="admin">Admin</option>
        </Select>
      </Form>
      <div role="status" className="text-sm">
        {sent &&
          (sent.link ? (
            <>
              <p>
                This server cannot send mail. Pass this link to {sent.email} yourself. It is shown only once and works
                for 7 days.
              </p>
              <p className="mt-2 font-mono text-xs wrap-anywhere">{sent.link}</p>
            </>
          ) : (
            <p className="text-good">Invitation sent to {sent.email}.</p>
          ))}
      </div>
    </div>
  );
}

export function Withdraw({ id, email }: { id: string; email: string }) {
  return (
    <ConfirmButton
      trigger="Withdraw"
      triggerLabel={`Withdraw the invitation to ${email}`}
      title={`Withdraw the invitation to ${email}?`}
      confirmLabel="Withdraw it"
      method="DELETE"
      path={`/workspace/invitations/${id}`}
    >
      The link stops working at once.
    </ConfirmButton>
  );
}

export function MemberActions({
  member,
  myRole,
  isMe,
}: {
  member: Workspace["members"][number];
  myRole: Role;
  isMe: boolean;
}) {
  const router = useRouter();
  const [problem, setProblem] = useState("");
  // The API decides; this only hides what it would refuse.
  const manages = RANK[myRole] >= RANK.admin && RANK[myRole] >= RANK[member.role];
  return (
    <div className="flex flex-wrap items-center gap-2">
      {manages ? (
        <select
          aria-label={`Role of ${member.display_name}, ${member.email}`}
          value={member.role}
          onChange={async (event) => {
            setProblem("");
            try {
              await send("PUT", `/workspace/members/${member.user_id}`, { role: event.target.value });
              router.refresh();
            } catch (error) {
              setProblem(error instanceof ApiError ? error.message : "That did not work. Try again.");
            }
          }}
          className="h-11 rounded-md border border-line-strong bg-ground px-3 text-sm"
        >
          {ROLES.filter((r) => RANK[r] <= RANK[myRole]).map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
      ) : (
        <span className="text-sm text-muted">{member.role}</span>
      )}
      {(manages || isMe) && (
        <ConfirmButton
          trigger={isMe ? "Leave" : "Remove"}
          triggerLabel={isMe ? "Leave this workspace" : `Remove ${member.display_name}, ${member.email}`}
          title={isMe ? "Leave this workspace?" : `Remove ${member.display_name}?`}
          confirmLabel={isMe ? "Leave it" : "Remove them"}
          method="DELETE"
          path={`/workspace/members/${member.user_id}`}
          redirectTo={isMe ? "/dashboard" : undefined}
        >
          {isMe ? "You lose access at once." : "They lose access at once."} What they created stays.
        </ConfirmButton>
      )}
      <p role="alert" className="basis-full text-sm text-bad empty:hidden">
        {problem}
      </p>
    </div>
  );
}

export function Rename({ name }: { name: string }) {
  const router = useRouter();
  return (
    <Form
      className="max-w-sm"
      submitLabel="Rename"
      pendingLabel="Renaming…"
      onSubmit={async (data) => {
        await send("PUT", "/workspace", { name: data.get("name") });
        router.refresh();
      }}
    >
      <Input label="Workspace name" name="name" defaultValue={name} required maxLength={100} />
    </Form>
  );
}
