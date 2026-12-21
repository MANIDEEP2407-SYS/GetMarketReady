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

export type Verification = {
  id: string;
  host: string;
  token: string;
  path: string;
  line: string;
  verified_at: string | null;
  last_checked_at: string | null;
  last_error: string | null;
};

export type Journey = {
  id: string;
  requirement_id: string | null;
  name: string;
  script: string;
  writes: boolean;
  status: "approved" | "draft";
  origin: "user" | "model";
  created_at: string;
  updated_at: string;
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
  verifications: Verification[];
  journeys: Journey[];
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

export type AuditState = "queued" | "running" | "complete" | "failed" | "cancelled";

export type AuditSummary = {
  id: string;
  application_id: string;
  state: AuditState;
  stage: string | null;
  trigger: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
};

export type CoverageItem = { check: string; performed: boolean; reason: string | null };

export type AgentRun = {
  id: string;
  agent: string;
  state: string;
  attempt: number;
  coverage: CoverageItem[];
  interpretation: {
    method: "model_inference";
    summary: string;
    components: Record<string, string>;
    dropped_unknown_ids: number;
  } | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
};

export type ProgressEntry = { id: number; agent: string | null; level: "info" | "warn" | "error"; message: string; at: string };

export type SourceProfile = {
  source: string;
  commit_sha: string | null;
  archive_sha256: string;
  files: { files_total: number; files_read: number; stopped_at_limit: boolean };
  services: { root: string; name: string; manifests: string[]; frameworks: string[]; dependency_count: number }[];
  prisma_provider: string | null;
  unreadable_manifests: string[];
};

export type AuditDetail = AuditSummary & {
  application_name: string;
  snapshot: { source_id: string; kind: SourceKind; label: string; sha256: string | null; commit_sha: string | null }[];
  profile: { sources: SourceProfile[] } | null;
  budget: { max_seconds?: number; model_usd?: number };
  config_version: string;
  cancel_requested: boolean;
  runs: AgentRun[];
  progress: ProgressEntry[];
  counts: { components: number; connections: number; findings: number; model_calls: number; model_cost_usd: number };
};

export type Location = { source: string; path: string; line: number; excerpt: string };

export type Evidence = {
  id: string;
  method: "static_analysis" | "runtime_observation" | "test_execution" | "model_inference";
  tool: string;
  tool_version: string | null;
  summary: string;
  locations: Location[];
  sha256: string;
  captured_at: string;
  files: string[];
};

export type TestStatus = "passed" | "failed" | "partially_passed" | "not_implemented" | "blocked" | "not_tested";

export type TestStep = {
  line: number;
  text: string;
  status: "passed" | "failed" | "skipped";
  ms: number;
  error: string;
};

export type TestResult = {
  id: string;
  journey_id: string | null;
  requirement_id: string | null;
  kind: "journey" | "page_load";
  name: string;
  host: string;
  status: TestStatus;
  actual: string | null;
  reason: string | null;
  steps: TestStep[];
  page_errors: string[];
  blocked_hosts: string[];
  evidence_id: string | null;
  duration_ms: number | null;
  files: string[];
};

export type RequirementResult = {
  id: string;
  kind: RequirementKind;
  text: string;
  status: TestStatus;
  reason: string | null;
  test_ids: string[];
};

export type ComponentKind = "page" | "service" | "endpoint" | "datastore" | "external";

export type MapComponent = {
  id: string;
  key: string;
  kind: ComponentKind;
  name: string;
  service: string | null;
  observed: "static" | "runtime";
  detail: Record<string, unknown>;
  evidence_id: string;
};

export type MapEdge = {
  id: string;
  source_id: string;
  target_id: string;
  kind: "calls" | "uses" | "calls_external";
  observed: "static" | "runtime";
  detail: Record<string, unknown>;
  evidence_id: string;
};

export type ArchitectureMap = { components: MapComponent[]; edges: MapEdge[]; evidence: Record<string, Evidence> };

export type Severity = "critical" | "high" | "medium" | "low" | "informational";

export type Finding = {
  id: string;
  agent: string;
  rule: string;
  title: string;
  description: string;
  impact: string;
  recommendation: string;
  severity: Severity;
  verification: "verified" | "hypothesis" | "disputed" | "refuted";
  confidence: number;
  observation: "static" | "runtime";
  component_id: string | null;
  subject: string | null;
  evidence: Evidence[];
  /** What the finding rests on. A model's opinion is always shown as one. */
  basis: "measured" | "read_from_source" | "model_opinion";
};

export type PageTiming = {
  ttfb_ms: number | null;
  dom_ready_ms: number | null;
  load_ms: number | null;
  lcp_ms: number | null;
  cls: number;
  requests: number;
  bytes: number;
  overflow_px: number;
  viewport_meta: boolean;
};

export type A11yViolation = {
  id: string;
  impact: "critical" | "serious" | "moderate" | "minor" | null;
  help: string;
  help_url: string;
  tags: string[];
  count: number;
  nodes: { target: string; html: string }[];
};

export type PageMeasurement = {
  id: string;
  url: string;
  final_url: string | null;
  host: string;
  status: "measured" | "blocked";
  reason: string | null;
  http_status: number | null;
  desktop: Partial<PageTiming>;
  mobile: Partial<PageTiming>;
  violations: A11yViolation[];
  blocked_hosts: string[];
  evidence_id: string | null;
  duration_ms: number | null;
  files: string[];
};

export type FeatureClass = "essential" | "valuable" | "optional" | "redundant" | "unnecessary" | "harmful";

export type FeatureAssessment = {
  id: string;
  requirement_id: string | null;
  feature: string;
  classification: FeatureClass;
  rationale: string;
  certainty: number;
  needs_user_confirmation: boolean;
  question: string | null;
  evidence_id: string;
  decision: "keep" | "remove" | "unsure" | null;
  decided_at: string | null;
  basis: "model_opinion";
};

export type RecentAudit = AuditSummary & { application_name: string; findings: number };
