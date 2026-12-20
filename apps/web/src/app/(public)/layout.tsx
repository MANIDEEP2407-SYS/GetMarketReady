import Link from "next/link";

import { Brand } from "@/components/brand";
import { ButtonLink } from "@/components/ui";
import { getOptionalMe } from "@/lib/api";

export default async function PublicLayout({ children }: LayoutProps<"/">) {
  const me = await getOptionalMe();
  return (
    <div className="mx-auto max-w-6xl px-5 sm:px-8">
      <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-4">
        <Brand />
        <nav aria-label="Main" className="flex items-center gap-2 text-sm">
          <Link href="/roadmap" className="flex min-h-11 items-center px-3 text-muted hover:text-ink">
            Roadmap
          </Link>
          {me ? (
            <ButtonLink href="/dashboard" variant="secondary">
              Dashboard
            </ButtonLink>
          ) : (
            <ButtonLink href="/sign-in" variant="secondary">
              Sign in
            </ButtonLink>
          )}
        </nav>
      </header>
      <main>{children}</main>
      <footer className="mt-24 border-t border-line py-8 text-sm text-muted">
        Vibe Audit AI is in development. Every feature on this site is marked as available or planned.
      </footer>
    </div>
  );
}
