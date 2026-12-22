import type { Metadata } from "next";
import Link from "next/link";

import { SignInForm } from "../forms";

export const metadata: Metadata = { title: "Sign in" };

export default function SignIn() {
  return (
    <>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight">Sign in</h1>
      <SignInForm />
      <p className="mt-6 text-sm text-muted">
        No account yet?{" "}
        <Link href="/sign-up" className="text-accent underline underline-offset-4">
          Create one
        </Link>
      </p>
      <p className="mt-2 text-sm text-muted">
        <Link href="/forgot-password" className="text-accent underline underline-offset-4">
          Forgot your password?
        </Link>
      </p>
    </>
  );
}
