import { formatDateTime } from "@/lib/format";
import { describeEvent } from "@/lib/labels";
import type { ActivityEvent } from "@/lib/types";

export function ActivityList({ events }: { events: ActivityEvent[] }) {
  return (
    <ul className="divide-y divide-line">
      {events.map((event) => (
        <li key={event.id} className="flex flex-wrap justify-between gap-x-6 gap-y-1 py-3 first:pt-0 last:pb-0">
          <div className="min-w-0">
            <p className="text-sm wrap-anywhere">{describeEvent(event)}</p>
            <p className="text-xs text-muted">{event.actor_email}</p>
          </div>
          <time dateTime={event.at} className="text-xs text-muted">
            {formatDateTime(event.at)}
          </time>
        </li>
      ))}
    </ul>
  );
}
