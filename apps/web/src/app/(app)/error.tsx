"use client";

import { Button } from "@/components/ui";

export default function AppErrorPage({ retry }: { error: Error; retry: () => void }) {
  return (
    <div role="alert" className="py-16 text-center">
      <h1 className="text-xl font-semibold">This page could not be loaded</h1>
      <p className="mx-auto mt-2 mb-6 max-w-md text-muted">
        The service did not respond as expected. Nothing you saved has been lost.
      </p>
      <Button onClick={() => retry()}>Try again</Button>
    </div>
  );
}
