"use client";

import { useRouter } from "next/navigation";

import { Form, Input, Password } from "@/components/form";
import { send } from "@/lib/client";

function useAuthSubmit(path: string) {
  const router = useRouter();
  return async (data: FormData) => {
    await send("POST", path, Object.fromEntries(data));
    router.push("/dashboard");
    router.refresh();
  };
}

export function SignInForm() {
  return (
    <Form onSubmit={useAuthSubmit("/auth/login")} submitLabel="Sign in" pendingLabel="Signing in…">
      <Input label="Email" name="email" type="email" autoComplete="username" required />
      <Password label="Password" name="password" autoComplete="current-password" required maxLength={128} />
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
