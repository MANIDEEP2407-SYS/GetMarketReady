// Mirrors the response models in apps/api.

export type Permission = "view" | "edit" | "authorize_testing" | "delete";

export type Me = {
  id: string;
  email: string;
  display_name: string;
  workspace_id: string;
  workspace_name: string;
  role: string;
  permissions: Permission[];
};

export type SourceKind = "url" | "github" | "archive" | "document";
export type RequirementKind = "feature" | "journey" | "external_service";
export type Environment = "local" | "staging" | "production";

export type ApplicationSummary = {
  id: string;
  name: string;
  description: string;
  environment: Environment;
  source_kinds: SourceKind[];
  created_at: string;
};

export type Source = {
  id: string;
  kind: SourceKind;
  label: string;
  locator: string | null;
  facts: {
    host?: string;
    ref?: string;
    commit_sha?: string;
    primary_language?: string | null;
    file_count?: number;
    unpacked_bytes?: number;
    extensions?: Record<string, number>;
    type?: string;
  };
  sha256: string | null;
  size_bytes: number | null;
  created_at: string;
};

export type Authorization = {
  id: string;
  target_host: string;
  statement: string;
  granted_by_email: string;
  granted_at: string;
  expires_at: string;
  revoked_at: string | null;
};

export type Application = {
  id: string;
  name: string;
  description: string;
  target_audience: string;
  main_purpose: string;
  environment: Environment;
  created_at: string;
  updated_at: string;
  requirements: { id: string; kind: RequirementKind; text: string }[];
  sources: Source[];
  authorizations: Authorization[];
};

export type ActivityEvent = {
  id: number;
  action: string;
  actor_email: string | null;
  detail: Record<string, string | number>;
  at: string;
};

export type ActivityPage = { items: ActivityEvent[]; next_before: number | null };

export type Capability = {
  id: string;
  area: "platform" | "audit" | "git" | "builder";
  name: string;
  summary: string;
  status: "available" | "planned";
  milestone: number;
};
