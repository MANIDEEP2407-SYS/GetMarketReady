import { Brand } from "@/components/brand";

/** Pages opened from a link in an email, signed in or not. */
export default function LinkLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="mx-auto flex min-h-dvh max-w-sm flex-col px-5 py-4">
      <header>
        <Brand />
      </header>
      <main className="py-12">{children}</main>
    </div>
  );
}
