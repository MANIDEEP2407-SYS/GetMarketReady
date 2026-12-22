import type { Metadata } from "next";

import { Confirm } from "./confirm";

export const metadata: Metadata = { title: "Confirm your email address" };

export default function VerifyEmail() {
  return (
    <>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight">Confirm your email address</h1>
      <Confirm />
    </>
  );
}
