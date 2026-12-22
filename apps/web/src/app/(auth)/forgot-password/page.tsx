import type { Metadata } from "next";

import { ForgotForm } from "../forms";

export const metadata: Metadata = { title: "Forgot your password" };

export default function ForgotPassword() {
  return (
    <>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight">Forgot your password?</h1>
      <ForgotForm />
    </>
  );
}
