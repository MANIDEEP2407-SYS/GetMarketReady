import type { Metadata } from "next";

import { ActivityList } from "@/components/activity-list";
import { ButtonLink, PageHeader, Panel } from "@/components/ui";
import { apiGet } from "@/lib/api";
import type { ActivityPage } from "@/lib/types";

export const metadata: Metadata = { title: "Activity" };

export default async function Activity({ searchParams }: PageProps<"/activity">) {
  const { before } = await searchParams;
  const cursor = typeof before === "string" && /^\d{1,15}$/.test(before) ? `&before=${before}` : "";
  const page = await apiGet<ActivityPage>(`/activity?limit=50${cursor}`);
  return (
    <>
      <PageHeader
        title="Activity"
        description="Every sign-in and change in this workspace. Entries cannot be edited or deleted."
      />
      <Panel title={cursor ? "Older entries" : "Latest entries"}>
        {page.items.length ? (
          <ActivityList events={page.items} />
        ) : (
          <p className="text-sm text-muted">There are no older entries.</p>
        )}
      </Panel>
      <div className="mt-4 flex gap-2">
        {cursor && (
          <ButtonLink href="/activity" variant="secondary">
            Back to latest
          </ButtonLink>
        )}
        {page.next_before && (
          <ButtonLink href={`/activity?before=${page.next_before}`} variant="secondary">
            Older entries
          </ButtonLink>
        )}
      </div>
    </>
  );
}
