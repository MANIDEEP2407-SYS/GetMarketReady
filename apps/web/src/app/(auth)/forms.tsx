"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Form, Input, Password } from "@/components/form";
import { ApiError, send } from "@/lib/client";

function useAuthSubmit(path: string) {
  const router = useRouter();
  return async (data: FormData) => {
    await send("POST", path, Object.fromEntries(data));
    // Someone who came from an invitation goes back to it. It is only ever that one page.
    const invitation = window.location.hash.match(/^#invitation=([\w-]+)$/)?.[1];
    router.push(invitation ? `/invitation#${invitation}` : "/dashboard");
    router.refresh();
  };
}

export function SignInForm() {
  const submit = useAuthSubmit("/auth/login");
  const [needsCode, setNeedsCode] = useState(false);
  return (
    <Form
      submitLabel="Sign in"
      pendingLabel="Signing in…"
      onSubmit={async (data) => {
        try {
          await submit(data);
        } catch (error) {
          if (!(error instanceof ApiError && error.code === "code_required")) throw error;
          setNeedsCode(true);
        }
      }}
    >
      <Input label="Email" name="email" type="email" autoComplete="username" required />
      <Password label="Password" name="password" autoComplete="current-password" required maxLength={128} />
      {needsCode && (
        <Input
          label="Code"
          name="code"
          autoComplete="one-time-code"
          autoFocus
          required
          minLength={6}
          maxLength={20}
          hint="From your authenticator app, or one of your recovery codes."
        />
      )}
    </Form>
  );
}

export function ForgotForm() {
  const [sent, setSent] = useState(false);
  if (sent)
    return (
      <p role="status">
        If that address has an account, a link to choose a new password is on its way. It works once, for one hour.
      </p>
    );
  return (
    <Form
      submitLabel="Send the link"
      pendingLabel="Sending…"
      onSubmit={async (data) => {
        await send("POST", "/auth/password/forgot", { email: data.get("email") });
        setSent(true);
      }}
    >
      <Input label="Email" name="email" type="email" autoComplete="username" required />
    </Form>
  );
}

export function SignUpForm() {
  return (
    <Form
      onSubmit={useAuthSubmit("/auth/register")}
      submitLabel="Create account"
      pendingLabel="Creating account…"
    >
      <Input label="Name" name="display_name" autoComplete="name" required maxLength={80} />
      <Input label="Email" name="email" type="email" autoComplete="username" required />
      <Password
        label="Password"
        name="password"
        autoComplete="new-password"
        required
        minLength={12}
        maxLength={128}
        hint="At least 12 characters. A few unrelated words work well."
      />
    </Form>
  );
}
