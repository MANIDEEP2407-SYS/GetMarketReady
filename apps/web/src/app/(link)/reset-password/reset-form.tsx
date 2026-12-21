"use client";

import Link from "next/link";
import { useState } from "react";

import { Form, Password } from "@/components/form";
import { send } from "@/lib/client";
import { useLinkToken } from "@/lib/link-token";

export function ResetForm() {
  const token = useLinkToken();
  const [done, setDone] = useState(false);
  if (done)
    return (
      <p role="status">
        Your password is changed, and every device was signed out.{" "}
        <Link href="/sign-in" className="text-accent underline underline-offset-4">
          Sign in
        </Link>
      </p>
    );
  return (
    <Form
      submitLabel="Save the new password"
      pendingLabel="Saving…"
      onSubmit={async (data) => {
        await send("POST", "/auth/password/reset", { token, password: data.get("password") });
        setDone(true);
      }}
    >
      <Password
        label="New password"
        name="password"
        autoComplete="new-password"
        required
        minLength={12}
        maxLength={128}
        hint="At least 12 characters. If two-step sign-in is on, it stays on."
      />
    </Form>
  );
}
