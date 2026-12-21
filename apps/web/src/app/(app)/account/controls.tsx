"use client";

import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";

import { Form, Input, Password } from "@/components/form";
import { Button } from "@/components/ui";
import { ApiError, send } from "@/lib/client";

function Action({ children, done, run }: { children: ReactNode; done?: string; run: () => Promise<void> }) {
  const router = useRouter();
  const [message, setMessage] = useState("");
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button
        variant="secondary"
        onClick={async () => {
          try {
            await run();
            setMessage(done ?? "");
            router.refresh();
          } catch (error) {
            setMessage(error instanceof ApiError ? error.message : "That did not work. Try again.");
          }
        }}
      >
        {children}
      </Button>
      <p role="status" className="text-sm text-muted">
        {message}
      </p>
    </div>
  );
}

export const ResendVerification = () => (
  <div className="mt-4">
    <Action done="Sent. The newest link is the one that works." run={() => send("POST", "/auth/verify-email/send")}>
      Send a new link
    </Action>
  </div>
);

export const EndSession = ({ id }: { id: string }) => (
  <Action run={() => send("DELETE", `/auth/sessions/${id}`)}>End</Action>
);

export const EndOthers = () => <Action run={() => send("POST", "/auth/sessions/end-others")}>End all others</Action>;

export function ChangePassword() {
  const router = useRouter();
  const [saved, setSaved] = useState(false);
  return (
    <div className="max-w-sm space-y-4">
      <Form
        submitLabel="Change password"
        pendingLabel="Changing…"
        onSubmit={async (data, form) => {
          setSaved(false);
          await send("POST", "/auth/password/change", Object.fromEntries(data));
          form.reset();
          setSaved(true);
          router.refresh();
        }}
      >
        <Password label="Current password" name="password" autoComplete="current-password" required maxLength={128} />
        <Password
          label="New password"
          name="new_password"
          autoComplete="new-password"
          required
          minLength={12}
          maxLength={128}
          hint="At least 12 characters."
        />
      </Form>
      <p role="status" className="text-sm text-good">
        {saved && "Password changed."}
      </p>
    </div>
  );
}

const CodeInput = ({ hint }: { hint: string }) => (
  <Input label="Code" name="code" autoComplete="one-time-code" required minLength={6} maxLength={20} hint={hint} />
);

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  return (
    <div className="space-y-4">
      <p role="status" className="max-w-prose text-sm">
        Save these recovery codes somewhere other than your phone. Each signs you in once if you lose your
        authenticator. They are not shown again.
      </p>
      <ul aria-label="Recovery codes" className="grid max-w-sm grid-cols-2 gap-2 font-mono text-sm">
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ul>
      <Button onClick={onDone}>I have saved them</Button>
    </div>
  );
}

export function TwoStep({
  available,
  enabled,
  codesLeft,
}: {
  available: boolean;
  enabled: boolean;
  codesLeft: number;
}) {
  const router = useRouter();
  const [setup, setSetup] = useState<{ secret: string; qr_svg: string } | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [action, setAction] = useState<"" | "codes" | "off">("");

  if (codes)
    return (
      <RecoveryCodes
        codes={codes}
        onDone={() => {
          setCodes(null);
          setSetup(null);
          setAction("");
          router.refresh();
        }}
      />
    );

  if (!available) return <p className="text-sm text-muted">Not available: this server has no encryption key.</p>;

  if (enabled)
    return (
      <div className="space-y-4">
        <p className="text-sm">
          On. {codesLeft} recovery {codesLeft === 1 ? "code" : "codes"} left.
        </p>
        {action ? (
          <Form
            key={action}
            className="max-w-sm"
            submitLabel={action === "off" ? "Turn off two-step sign-in" : "Replace the recovery codes"}
            pendingLabel="Checking…"
            actions={
              <Button type="button" variant="secondary" onClick={() => setAction("")}>
                Keep as it is
              </Button>
            }
            onSubmit={async (data) => {
              const body = Object.fromEntries(data);
              if (action === "off") {
                await send("POST", "/auth/mfa/disable", body);
                setAction("");
                router.refresh();
              } else {
                const made = await send<{ recovery_codes: string[] }>("POST", "/auth/mfa/recovery-codes", body);
                setCodes(made.recovery_codes);
              }
            }}
          >
            <Password label="Password" name="password" autoComplete="current-password" required maxLength={128} />
            <CodeInput hint="From your authenticator app, or a recovery code." />
          </Form>
        ) : (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setAction("codes")}>
              New recovery codes
            </Button>
            <Button variant="secondary" onClick={() => setAction("off")}>
              Turn off
            </Button>
          </div>
        )}
      </div>
    );

  if (setup)
    return (
      <div className="space-y-4">
        <p className="max-w-prose text-sm">
          Scan this with an authenticator app, or type the key in. Then enter the code the app shows.
        </p>
        {/* Drawn by our own API; an <img> cannot run anything inside it. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          alt="QR code for your authenticator app"
          className="size-52 rounded-md bg-white"
          src={`data:image/svg+xml;utf8,${encodeURIComponent(setup.qr_svg)}`}
        />
        <p className="text-sm">
          Key: <code className="font-mono wrap-anywhere">{setup.secret}</code>
        </p>
        <Form
          className="max-w-sm"
          submitLabel="Turn on two-step sign-in"
          pendingLabel="Checking…"
          onSubmit={async (data) => {
            const made = await send<{ recovery_codes: string[] }>("POST", "/auth/mfa/enable", {
              code: data.get("code"),
            });
            setCodes(made.recovery_codes);
          }}
        >
          <CodeInput hint="Six digits. This also signs out your other devices." />
        </Form>
      </div>
    );

  return (
    <Form
      key="start"
      className="max-w-sm"
      submitLabel="Set up two-step sign-in"
      pendingLabel="Checking…"
      onSubmit={async (data) => {
        setSetup(await send("POST", "/auth/mfa/setup", { password: data.get("password") }));
      }}
    >
      <Password label="Password" name="password" autoComplete="current-password" required maxLength={128} />
    </Form>
  );
}
