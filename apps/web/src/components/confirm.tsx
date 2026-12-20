"use client";

import { useRouter } from "next/navigation";
import { useId, useRef, useState, type ReactNode } from "react";

import { ApiError, send } from "@/lib/client";

import { Button } from "./ui";

/** A button that asks before making one irreversible request. */
export function ConfirmButton({
  trigger,
  triggerLabel,
  variant = "quiet",
  title,
  children,
  confirmLabel,
  method,
  path,
  redirectTo,
}: {
  trigger: ReactNode;
  triggerLabel?: string;
  variant?: "quiet" | "danger";
  title: string;
  children: ReactNode;
  confirmLabel: string;
  method: "POST" | "DELETE";
  path: string;
  redirectTo?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState("");

  async function confirm() {
    if (pending) return;
    setPending(true);
    setFailure("");
    try {
      await send(method, path);
      dialog.current?.close();
      if (redirectTo) router.push(redirectTo);
      router.refresh();
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      setFailure(error.message);
    } finally {
      setPending(false);
    }
  }

  return (
    <>
      <Button
        variant={variant}
        aria-label={triggerLabel}
        onClick={() => {
          setFailure("");
          dialog.current?.showModal();
        }}
      >
        {trigger}
      </Button>
      <dialog
        ref={dialog}
        aria-labelledby={titleId}
        className="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-lg border border-line bg-surface p-6 text-ink"
      >
        <h2 id={titleId} className="text-lg font-semibold wrap-anywhere">
          {title}
        </h2>
        <div className="mt-2 text-sm text-muted">{children}</div>
        <p role="alert" className="mt-3 text-sm text-bad empty:hidden">
          {failure}
        </p>
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => dialog.current?.close()}>
            Cancel
          </Button>
          <Button variant="danger" aria-disabled={pending} onClick={confirm}>
            {pending ? "Working…" : confirmLabel}
          </Button>
        </div>
      </dialog>
    </>
  );
}
