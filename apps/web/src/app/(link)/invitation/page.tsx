import type { Metadata } from "next";

import { getOptionalMe } from "@/lib/api";

import { Invitation } from "./invitation";

export const metadata: Metadata = { title: "Invitation" };

export default async function InvitationPage() {
  const me = await getOptionalMe();
  return (
    <>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight">Join a workspace</h1>
      <Invitation signedInAs={me?.email ?? null} />
    </>
  );
}
