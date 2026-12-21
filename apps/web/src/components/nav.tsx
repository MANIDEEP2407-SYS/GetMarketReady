"use client";

import { Activity, AppWindow, CircleUser, Hammer, LayoutDashboard, LogOut, Map, Users } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import { send } from "@/lib/client";
import { cn } from "@/lib/format";
import type { WorkspaceSummary } from "@/lib/types";

const items = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/applications", label: "Applications", icon: AppWindow },
  { href: "/builder", label: "Builder", icon: Hammer },
  { href: "/activity", label: "Activity", icon: Activity },
  { href: "/roadmap", label: "Roadmap", icon: Map },
  { href: "/workspace", label: "Workspace", icon: Users },
  { href: "/account", label: "Account", icon: CircleUser },
];

export function Nav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Main" className="-mx-2 flex overflow-x-auto px-2 sm:gap-1 lg:mx-0 lg:flex-col lg:px-0">
      {items.map(({ href, label, icon: Icon }) => {
        const current = pathname === href || pathname.startsWith(`${href}/`);
        return (
          <Link
            key={href}
            href={href}
            aria-current={current ? "page" : undefined}
            className={cn(
              "flex min-h-11 items-center gap-3 rounded-md px-2.5 text-sm sm:px-3",
              current ? "bg-raised text-ink" : "text-muted hover:text-ink",
            )}
          >
            <Icon className="hidden size-4 sm:block" aria-hidden />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

/** Which workspace every page shows. Plain text for the many people who have only one. */
export function WorkspaceSwitcher({ workspaces }: { workspaces: WorkspaceSummary[] }) {
  const router = useRouter();
  const current = workspaces.find((w) => w.current);
  if (workspaces.length < 2) return <p className="truncate px-3 text-sm">{current?.name}</p>;
  return (
    <select
      aria-label="Workspace"
      value={current?.id}
      onChange={async (event) => {
        // Only fails if access was just removed; the refresh then shows what is left.
        await send("POST", `/workspaces/${event.target.value}/open`).catch(() => undefined);
        // The page open now may belong to the workspace being left.
        router.push("/dashboard");
        router.refresh();
      }}
      className="h-11 w-full min-w-0 rounded-md border border-line bg-ground px-2 text-sm"
    >
      {workspaces.map((w) => (
        <option key={w.id} value={w.id}>
          {w.name}
        </option>
      ))}
    </select>
  );
}

export function SignOut() {
  const router = useRouter();
  return (
    <button
      type="button"
      onClick={async () => {
        // An already expired session is also signed out, so the outcome does not matter here.
        await send("POST", "/auth/logout").catch(() => undefined);
        router.push("/");
        router.refresh();
      }}
      className="flex min-h-11 items-center gap-3 rounded-md px-3 text-sm text-muted hover:text-ink"
    >
      <LogOut className="size-4" aria-hidden />
      Sign out
    </button>
  );
}
