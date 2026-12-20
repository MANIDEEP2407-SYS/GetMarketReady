import { redirect } from "next/navigation";

import { Brand } from "@/components/brand";
import { getOptionalMe } from "@/lib/api";

export default async function AuthLayout({ children }: LayoutProps<"/">) {
  if (await getOptionalMe()) redirect("/dashboard");
  return (
    <div className="mx-auto flex min-h-dvh max-w-sm flex-col px-5 py-4">
      <header>
        <Brand />
      </header>
      <main className="py-12">{children}</main>
    </div>
  );
}
