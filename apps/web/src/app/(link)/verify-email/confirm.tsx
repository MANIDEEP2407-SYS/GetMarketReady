"use client";

import Link from "next/link";
import { useState } from "react";

import { Form } from "@/components/form";
import { send } from "@/lib/client";
import { useLinkToken } from "@/lib/link-token";

/** Confirms on a click, not on load: mail scanners open links, and each link works only once. */
export function Confirm() {
  const token = useLinkToken();
  const [done, setDone] = useState(false);
  if (done)
    return (
      <p role="status">
        Your address is confirmed.{" "}
        <Link href="/dashboard" className="text-accent underline underline-offset-4">
          Continue
        </Link>
      </p>
    );
  return (
    <Form
      submitLabel="Confirm this address"
      pendingLabel="Confirming…"
      onSubmit={async () => {
        await send("POST", "/auth/verify-email", { token });
        setDone(true);
      }}
    >
      <p className="text-sm text-muted">This confirms that you can read mail sent to this address.</p>
    </Form>
  );
}
