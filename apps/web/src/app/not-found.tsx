import type { Metadata } from "next";

import { ButtonLink } from "@/components/ui";

export const metadata: Metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <main className="px-5 py-24 text-center">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <p className="mx-auto mt-2 mb-6 max-w-md text-muted">
        It may have been deleted, or it belongs to a workspace you are not in.
      </p>
      <ButtonLink href="/dashboard">Go to the dashboard</ButtonLink>
    </main>
  );
}
