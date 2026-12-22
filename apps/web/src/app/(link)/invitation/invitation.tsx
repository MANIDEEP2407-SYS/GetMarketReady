"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Form } from "@/components/form";
import { Button, ButtonLink } from "@/components/ui";
import { ApiError, send } from "@/lib/client";
import { useLinkToken } from "@/lib/link-token";
import type { Role } from "@/lib/types";

type Preview = { workspace_name: string; email: string; role: Role };

export function Invitation({ signedInAs }: { signedInAs: string | null }) {
  const router = useRouter();
  const token = useLinkToken();
  const [preview, setPreview] = useState<Preview | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    if (!token) return;
    let current = true;
    send<Preview>("POST", "/invitations/preview", { token }).then(
      (found) => current && setPreview(found),
      (error) => current && setProblem(error instanceof ApiError ? error.message : "Something went wrong. Try again."),
    );
    return () => {
      current = false;
    };
  }, [token]);

  if (problem) return <p role="alert">{problem}</p>;
  if (!preview)
    return <p role="status">{token ? "Looking up the invitation…" : "Open the link from your invitation."}</p>;

  const about = (
    <p className="wrap-anywhere">
      {preview.email} is invited to join <strong>{preview.workspace_name}</strong> as {preview.role}.
    </p>
  );

  if (!signedInAs)
    return (
      <div className="space-y-5">
        {about}
        <p className="text-sm text-muted">Sign in with that address, or create an account for it.</p>
        <div className="flex flex-wrap gap-2">
          <ButtonLink href={`/sign-in#invitation=${token}`}>Sign in</ButtonLink>
          <ButtonLink variant="secondary" href={`/sign-up#invitation=${token}`}>
            Create an account
          </ButtonLink>
        </div>
      </div>
    );

  if (signedInAs !== preview.email)
    return (
      <div className="space-y-5">
        {about}
        <p className="text-sm wrap-anywhere">You are signed in as {signedInAs}. Sign out to use the invitation.</p>
        <Button
          onClick={async () => {
            await send("POST", "/auth/logout").catch(() => undefined);
            router.refresh();
          }}
        >
          Sign out
        </Button>
      </div>
    );

  return (
    <Form
      submitLabel="Join the workspace"
      pendingLabel="Joining…"
      onSubmit={async () => {
        await send("POST", "/invitations/accept", { token });
        router.push("/dashboard");
        router.refresh();
      }}
    >
      {about}
      <p className="text-sm text-muted">Your own workspace stays yours. You can switch between them at any time.</p>
    </Form>
  );
}
