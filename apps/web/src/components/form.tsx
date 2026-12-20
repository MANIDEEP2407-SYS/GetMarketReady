"use client";

import {
  createContext,
  useContext,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type FocusEvent,
  type FormEvent,
  type ReactNode,
} from "react";

import { ApiError } from "@/lib/client";
import { cn } from "@/lib/format";

import { Button } from "./ui";

type Control = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
type Errors = Record<string, string>;

const isControl = (el: unknown): el is Control =>
  (el instanceof HTMLInputElement ||
    el instanceof HTMLTextAreaElement ||
    el instanceof HTMLSelectElement) &&
  el.name !== "";

const ErrorsContext = createContext<Errors>({});

/**
 * Uses the browser's own constraints, but shows messages in the page: after a field loses focus,
 * or for every field on submit. Errors from the API land on the same fields.
 */
export function Form({
  onSubmit,
  submitLabel,
  pendingLabel,
  actions,
  children,
  className,
}: {
  onSubmit: (data: FormData, form: HTMLFormElement) => Promise<void>;
  submitLabel: string;
  pendingLabel: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const form = useRef<HTMLFormElement>(null);
  const [errors, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const [pending, setPending] = useState(false);

  function focusFirst(found: Errors) {
    const controls = Array.from(form.current?.elements ?? []);
    controls.find((el): el is Control => isControl(el) && el.name in found)?.focus();
  }

  function check(event: FocusEvent | FormEvent) {
    const el = event.target;
    if (!isControl(el)) return;
    const { name, validationMessage } = el;
    const leaving = event.type === "blur";
    if (leaving && !el.value && !errors[name]) return; // tabbing past an untouched field
    if (!leaving && !errors[name]) return; // do not interrupt typing
    setErrors((current) => {
      const next = { ...current };
      if (validationMessage) next[name] = validationMessage;
      else delete next[name];
      return next;
    });
    if (leaving) setAnnouncement(validationMessage);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const target = event.currentTarget;
    const found: Errors = {};
    for (const el of Array.from(target.elements)) {
      if (isControl(el) && !el.validity.valid) found[el.name] ??= el.validationMessage;
    }
    setErrors(found);
    setFailure("");
    if (Object.keys(found).length) return focusFirst(found);

    setPending(true);
    try {
      await onSubmit(new FormData(target), target);
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      // List items come back as "expected_features.3"; show them on the list's own field.
      const onFields = Object.fromEntries(
        Object.entries(error.fields)
          .map(([name, message]) => [name.split(".")[0], message])
          .filter(([name]) => target.elements.namedItem(name)),
      );
      setErrors(onFields);
      if (Object.keys(onFields).length) focusFirst(onFields);
      else setFailure(error.message);
    } finally {
      setPending(false);
    }
  }

  return (
    <form
      ref={form}
      noValidate
      onSubmit={submit}
      onBlur={check}
      onInput={check}
      className={cn("space-y-5", className)}
    >
      <ErrorsContext value={errors}>{children}</ErrorsContext>
      <p role="alert" className={cn("text-sm text-bad", !failure && "sr-only")}>
        {failure}
      </p>
      <p role="status" className="sr-only">
        {announcement}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" aria-disabled={pending}>
          {pending ? pendingLabel : submitLabel}
        </Button>
        {actions}
      </div>
    </form>
  );
}

const control =
  "block w-full rounded-md border border-line-strong bg-ground px-3 text-base text-ink aria-invalid:border-bad";

type FieldProps = { label: string; hint?: ReactNode; name: string };

function useField(name: string, hint: ReactNode) {
  const id = useId();
  const error = useContext(ErrorsContext)[name];
  const describedBy = [error && `${id}-error`, hint && `${id}-hint`].filter(Boolean).join(" ");
  return {
    id,
    error,
    aria: { "aria-invalid": Boolean(error), "aria-describedby": describedBy || undefined },
  };
}

function Wrapper({
  id,
  label,
  hint,
  error,
  children,
}: {
  id: string;
  label: string;
  hint?: ReactNode;
  error?: string;
  children: ReactNode;
}) {
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium">
        {label}
      </label>
      {children}
      {error && (
        <p id={`${id}-error`} className="mt-1.5 text-sm text-bad">
          {error}
        </p>
      )}
      {hint && (
        <p id={`${id}-hint`} className="mt-1.5 text-sm text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

export function Input({ label, hint, className, ...props }: ComponentProps<"input"> & FieldProps) {
  const { id, error, aria } = useField(props.name, hint);
  return (
    <Wrapper {...{ id, label, hint, error }}>
      <input id={id} className={cn(control, "h-11 file:mr-3", className)} {...aria} {...props} />
    </Wrapper>
  );
}

export function Textarea({ label, hint, className, ...props }: ComponentProps<"textarea"> & FieldProps) {
  const { id, error, aria } = useField(props.name, hint);
  return (
    <Wrapper {...{ id, label, hint, error }}>
      <textarea id={id} rows={3} className={cn(control, "py-2.5", className)} {...aria} {...props} />
    </Wrapper>
  );
}

export function Select({ label, hint, className, ...props }: ComponentProps<"select"> & FieldProps) {
  const { id, error, aria } = useField(props.name, hint);
  return (
    <Wrapper {...{ id, label, hint, error }}>
      <select id={id} className={cn(control, "h-11", className)} {...aria} {...props} />
    </Wrapper>
  );
}

export function Password({ label, hint, ...props }: ComponentProps<"input"> & FieldProps) {
  const { id, error, aria } = useField(props.name, hint);
  const [shown, setShown] = useState(false);
  return (
    <Wrapper {...{ id, label, hint, error }}>
      <div className="relative">
        <input
          id={id}
          type={shown ? "text" : "password"}
          className={cn(control, "h-11 pr-18")}
          {...aria}
          {...props}
        />
        <button
          type="button"
          onClick={() => setShown(!shown)}
          aria-label={shown ? "Hide password" : "Show password"}
          className="absolute inset-y-0 right-0 w-16 rounded-md text-sm text-muted hover:text-ink"
        >
          {shown ? "Hide" : "Show"}
        </button>
      </div>
    </Wrapper>
  );
}

export function Checkbox({ label, ...props }: ComponentProps<"input"> & FieldProps) {
  const { id, error, aria } = useField(props.name, null);
  return (
    <div>
      <label htmlFor={id} className="flex min-h-11 items-start gap-3 py-1.5 text-sm">
        <input id={id} type="checkbox" className="mt-0.5 size-5 shrink-0" {...aria} {...props} />
        <span>{label}</span>
      </label>
      {error && (
        <p id={`${id}-error`} className="mt-1 text-sm text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
