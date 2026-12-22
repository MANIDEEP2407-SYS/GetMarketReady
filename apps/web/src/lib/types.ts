// Mirrors the response models in apps/api.

export type Permission = "view" | "edit" | "authorize_testing" | "delete" | "manage_members";

export type Role = "owner" | "admin" | "member" | "viewer";

export type Me = {
  id: string;
  email: string;
  display_name: string;
  workspace_id: string;
  workspace_name: string;
  role: Role;
  permissions: Permission[];
  must_verify_email: boolean;
};

export type WorkspaceSummary = { id: string; name: string; role: Role; current: boolean };

type Limit = { used: number; limit: number };

export type Workspace = {
  id: string;
  name: string;
  role: Role;
  members: { user_id: string; email: string; display_name: string; role: Role; joined_at: string }[];
  invitations: { id: string; email: string; role: Role; expires_at: string }[];
  usage: Record<
    "applications" | "builder_projects" | "audits_today" | "storage_bytes" | "members" | "model_usd_30_days",
    Limit
  >;
};

export type CiOverview = {
  tokens: { id: string; name: string; created_at: string; expires_at: string; last_used_at: string | null }[];
  runs: {
    audit_id: string;
    state: AuditSummary["state"];
    branch: string;
    base_branch: string | null;
    commit_sha: string;
    created_at: string;
  }[];
};

export type Account = {
  email: string;
  email_verified: boolean;
  mail_available: boolean;
  mfa_available: boolean;
  mfa_enabled: boolean;
  recovery_codes_left: number;
  sessions: {
    id: string;
    created_at: string;
    expires_at: string;
    ip: string | null;
    user_agent: string | null;
    current: boolean;
  }[];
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
  snapshot: { source_id: string | null; kind: SourceKind; label: string; sha256: string | null; commit_sha: string | null }[];
  profile: { sources: SourceProfile[] } | null;
  budget: { max_seconds?: number; model_usd?: number };
  config_version: string;
  cancel_requested: boolean;
  runs: AgentRun[];
  progress: ProgressEntry[];
  counts: { components: number; connections: number; findings: number; model_calls: number; model_cost_usd: number };
  scores: Scores | null;
};

export type Deduction = { finding_id: string; points: number; reason: string };

export type DimensionScore = {
  dimension: "network" | "security" | "functional" | "product";
  rules_version: string;
  coverage: number;
  value: number | null;
  withheld_reason: string | null;
  deductions: Deduction[];
};

export type Readiness = {
  rules_version: string;
  value: number | null;
  withheld_reason: string | null;
  provisional: boolean;
  caps: string[];
};

export type Scores = { rules_version: string; readiness: Readiness; dimensions: DimensionScore[] };

export type Reconciliation = {
  relation: "corroborates" | "contradicts";
  previous: Finding["verification"];
  note: string;
  related_finding_id: string | null;
  evidence_ids: string[];
};

export type Priority = {
  impact: number;
  likelihood: number;
  confidence: number;
  effort: "small" | "medium" | "large";
  value: number;
};

export type ReportFinding = Omit<Finding, "evidence" | "component_id" | "observation"> & {
  priority: Priority;
  evidence_ids: string[];
};

export type ReportEvidence = Omit<Evidence, "id" | "files">;

export type Report = {
  format: string;
  generated_at: string;
  audit: {
    id: string;
    application_id: string;
    application_name: string;
    state: string;
    created_at: string;
    finished_at: string | null;
    config_version: string;
  };
  rules_version: string | null;
  readiness: Readiness | null;
  dimensions: DimensionScore[];
  summary: { text: string; finding_ids: string[] }[];
  findings: ReportFinding[];
  evidence: Record<string, ReportEvidence>;
  requirements: { text: string; kind: string; status: TestStatus; reason: string | null }[];
  coverage: { agent: string; state: string; items: CoverageItem[] }[];
};

export type BriefFinding = Pick<Finding, "id" | "agent" | "rule" | "title" | "severity" | "verification" | "subject">;

export type Comparison = {
  before: { id: string; created_at: string };
  after: { id: string; created_at: string };
  same_rules_version: boolean;
  readiness: { before: number | null; after: number | null; change: number | null };
  dimensions: { dimension: string; before: number | null; after: number | null; change: number | null }[];
  new: BriefFinding[];
  resolved: BriefFinding[];
  unchanged: number;
  coverage_changes: {
    agent: string;
    only_before: string[];
    only_after: string[];
    unread_before: string[];
    unread_after: string[];
    ran_before: boolean;
    ran_after: boolean;
    findings_only_before: BriefFinding[];
    findings_only_after: BriefFinding[];
  }[];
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
  /** Set when the Chief agent compared this finding with other evidence. */
  reconciliation?: Reconciliation | null;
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

export type BuilderState = "planning" | "plan_ready" | "generating" | "ready" | "changing" | "failed";

export type BuilderPlan = {
  summary: string;
  features: { name: string; description: string }[];
  files: { path: string; purpose: string }[];
  run: string;
};

export type BuilderVersion = {
  number: number;
  kind: "generated" | "change" | "restored";
  request: string | null;
  summary: string;
  files: { path: string; size: number; sha256: string }[];
  sha256: string;
  size_bytes: number;
  created_at: string;
  parent_number: number | null;
};

export type BuilderProjectSummary = {
  id: string;
  name: string;
  state: BuilderState;
  error: string | null;
  created_at: string;
  updated_at: string;
};

export type BuilderProject = BuilderProjectSummary & {
  prompt: string;
  plan: BuilderPlan | null;
  plan_approved_at: string | null;
  budget_usd: string;
  spent_usd: string;
  application_id: string | null;
  checkpoints: BuilderVersion[];
  max_checkpoints: number;
};

export type BuilderChange = {
  path: string;
  status: "added" | "changed" | "deleted";
  added: number;
  removed: number;
  diff: string;
  truncated: boolean;
};

export type BuilderStatus = { model: boolean; budget_usd: number; max_files: number; max_checkpoints: number; can_run: boolean };

export type Outcome = "resolved" | "not_resolved" | "regressed" | "not_checked";

export type CycleSummary = {
  id: string;
  number: number;
  state: "open" | "complete" | "cancelled";
  baseline_audit_id: string;
  followup_audit_id: string | null;
  created_at: string;
  completed_at: string | null;
  findings: number;
  outcomes: Partial<Record<Outcome | "undecided", number>>;
};

export type CycleFinding = {
  finding: BriefFinding;
  outcome: Outcome | null;
  note: string | null;
  followup_finding_ids: string[];
  evidence_ids: string[];
  basis: {
    agent: string;
    baseline_checks: string[];
    followup_run: string | null;
    missing_checks: string[];
    unread_source: string[];
    followup_sources: { label: string | null; sha256: string | null }[];
  } | null;
  decided_at: string | null;
};

export type Cycle = CycleSummary & {
  application_id: string;
  application_name: string;
  followup_state: AuditState | null;
  builder_project_id: string | null;
  builder_state: BuilderState | null;
  fix_request: string | null;
  fix_from_version: number | null;
  fix_version: number | null;
  fix_requested_at: string | null;
  suggested_fix: string | null;
  changes: { introduced: BriefFinding[]; returned: BriefFinding[]; compared_agents: string[] } | null;
  chosen: CycleFinding[];
};
