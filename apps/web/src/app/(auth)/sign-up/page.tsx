import type { Metadata } from "next";
import Link from "next/link";

import { SignUpForm } from "../forms";

export const metadata: Metadata = { title: "Create an account" };

export default function SignUp() {
  return (
    <>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight">Create an account</h1>
      <SignUpForm />
      <p className="mt-6 text-sm text-muted">
        Already have an account?{" "}
        <Link href="/sign-in" className="text-accent underline underline-offset-4">
          Sign in
        </Link>
      </p>
    </>
  );
}
