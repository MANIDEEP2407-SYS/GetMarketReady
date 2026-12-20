import Link from "next/link";

/** Four strands resolving into one verdict. */
export function Brand({ href = "/" }: { href?: string }) {
  return (
    <Link href={href} className="inline-flex min-h-11 items-center gap-2.5 font-semibold tracking-tight">
      <svg viewBox="0 0 24 24" className="size-6" fill="none" strokeWidth="2" strokeLinecap="round" aria-hidden>
        <path d="M2 4c8 0 8 8 15 8" className="stroke-network" />
        <path d="M2 9.3c7 0 8 2.7 15 2.7" className="stroke-security" />
        <path d="M2 14.7C9 14.7 10 12 17 12" className="stroke-functional" />
        <path d="M2 20c8 0 8-8 15-8" className="stroke-product" />
        <circle cx="20" cy="12" r="2" className="fill-ink stroke-ink" />
      </svg>
      Vibe Audit AI
    </Link>
  );
}
