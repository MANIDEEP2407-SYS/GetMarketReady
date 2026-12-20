"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, type KeyboardEvent } from "react";

import { Form, Input } from "@/components/form";
import { ApiError, send } from "@/lib/client";
import { cn } from "@/lib/format";

// The API enforces these too. Checking here avoids a long upload that is bound to fail.
const maxMegabytes = { archive: 50, document: 10 };

const tabs = [
  { id: "url", label: "URL" },
  { id: "github", label: "GitHub" },
  { id: "archive", label: "ZIP" },
  { id: "document", label: "Document" },
] as const;

export function SourceForm({ applicationId }: { applicationId: string }) {
  const router = useRouter();
  const [active, setActive] = useState<(typeof tabs)[number]["id"]>("url");
  const list = useRef<HTMLDivElement>(null);
  const base = `/applications/${applicationId}/sources`;

  function onKeyDown(event: KeyboardEvent) {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = (tabs.findIndex((t) => t.id === active) + step + tabs.length) % tabs.length;
    setActive(tabs[next].id);
    list.current?.querySelectorAll<HTMLElement>("[role=tab]")[next].focus();
  }

  async function add(path: string, body: unknown, form: HTMLFormElement) {
    await send("POST", `${base}/${path}`, body);
    form.reset();
    router.refresh();
  }

  async function upload(kind: keyof typeof maxMegabytes, data: FormData, form: HTMLFormElement) {
    const limit = maxMegabytes[kind];
    if ((data.get("file") as File).size > limit * 1024 * 1024) {
      const message = `This file is too large. The limit is ${limit} MB.`;
      throw new ApiError(413, message, { file: message });
    }
    data.set("kind", kind);
    await add("upload", data, form);
  }

  return (
    <div className="rounded-md border border-line bg-ground p-4">
      <div
        ref={list}
        role="tablist"
        aria-label="Source type"
        onKeyDown={onKeyDown}
        className="mb-4 flex gap-1 overflow-x-auto"
      >
        {tabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`tab-${tab.id}`}
            aria-selected={active === tab.id}
            aria-controls="source-panel"
            tabIndex={active === tab.id ? 0 : -1}
            onClick={() => setActive(tab.id)}
            className={cn(
              "min-h-11 rounded-md px-3 text-sm",
              active === tab.id ? "bg-raised font-medium text-ink" : "text-muted hover:text-ink",
            )}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div id="source-panel" role="tabpanel" aria-labelledby={`tab-${active}`} key={active}>
        {active === "url" && (
          <Form
            submitLabel="Add URL"
            pendingLabel="Adding…"
            onSubmit={(data, form) => add("url", { url: data.get("url") }, form)}
          >
            <Input
              label="Public URL"
              name="url"
              type="url"
              required
              maxLength={2000}
              placeholder="https://staging.example.com"
              hint="Saved but not visited yet. Local addresses need the local agent, which is planned."
            />
          </Form>
        )}
        {active === "github" && (
          <Form
            submitLabel="Add repository"
            pendingLabel="Checking with GitHub…"
            onSubmit={(data, form) =>
              add("github", { repository: data.get("repository"), ref: data.get("ref") || null }, form)
            }
          >
            <Input
              label="Public repository"
              name="repository"
              required
              maxLength={300}
              placeholder="owner/name"
              hint="Private repositories need the GitHub App, which is planned."
            />
            <Input
              label="Branch, tag or commit (optional)"
              name="ref"
              maxLength={200}
              hint="Leave empty for the default branch."
            />
          </Form>
        )}
        {active === "archive" && (
          <Form
            submitLabel="Upload ZIP"
            pendingLabel="Uploading…"
            onSubmit={(data, form) => upload("archive", data, form)}
          >
            <Input
              label="Source code as a ZIP file"
              name="file"
              type="file"
              accept=".zip,application/zip"
              required
              className="py-1.5"
              hint="Up to 50 MB. Leave out node_modules, build output and any file with secrets, such as .env."
            />
          </Form>
        )}
        {active === "document" && (
          <Form
            submitLabel="Upload document"
            pendingLabel="Uploading…"
            onSubmit={(data, form) => upload("document", data, form)}
          >
            <Input
              label="Requirements, design or API specification"
              name="file"
              type="file"
              accept=".pdf,.md,.txt,.json,.yaml,.yml,.docx"
              required
              className="py-1.5"
              hint="PDF, Word, Markdown, text, JSON or YAML, up to 10 MB."
            />
          </Form>
        )}
      </div>
    </div>
  );
}
