import Link from "next/link";

import { Brand } from "@/components/brand";
import { Nav, SignOut } from "@/components/nav";
import { getMe } from "@/lib/api";

export default async function AppLayout({ children }: LayoutProps<"/">) {
  const me = await getMe();
  return (
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[15rem_1fr]">
      <a
        href="#content"
        className="sr-only z-10 rounded-md bg-ink p-3 text-ground focus:not-sr-only focus:absolute focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <div className="border-b border-line px-4 py-2 lg:border-r lg:border-b-0 lg:py-4">
        <div className="flex flex-col gap-1 lg:sticky lg:top-4 lg:h-[calc(100dvh-2rem)] lg:gap-6">
          <div className="flex items-center justify-between lg:px-3">
            <Brand href="/dashboard" />
            <div className="lg:hidden">
              <SignOut />
            </div>
          </div>
          <Nav />
          <div className="mt-auto hidden lg:block">
            <p className="truncate px-3 text-sm">{me.workspace_name}</p>
            <p className="truncate px-3 pb-2 text-xs text-muted">{me.email}</p>
            <SignOut />
          </div>
        </div>
      </div>
      <main id="content" tabIndex={-1} className="min-w-0 px-4 py-8 outline-none sm:px-8">
        <div className="mx-auto max-w-5xl">
          {me.must_verify_email && (
            <p className="mb-6 rounded-md border border-line-strong p-3 text-sm">
              Confirm your email address to authorize testing of a live site. The link is in your inbox; you can send
              another from your{" "}
              <Link href="/account" className="text-accent underline underline-offset-4">
                account page
              </Link>
              .
            </p>
          )}
          {children}
        </div>
      </main>
    </div>
  );
}
