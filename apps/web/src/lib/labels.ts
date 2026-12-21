import type { ActivityEvent, Environment, RequirementKind, SourceKind, TestStatus } from "./types";

export const environmentLabel: Record<Environment, string> = {
  local: "Local",
  staging: "Staging or test",
  production: "Production",
};

export const sourceLabel: Record<SourceKind, string> = {
  url: "URL",
  github: "GitHub",
  archive: "ZIP",
  document: "Document",
};

export const requirementLabel: Record<RequirementKind, string> = {
  feature: "Expected features",
  journey: "User journeys",
  external_service: "External services",
};

export function describeEvent({ action, detail }: ActivityEvent): string {
  switch (action) {
    case "account.registered":
      return "Created the account";
    case "session.started":
      return detail.second_step === "recovery_code" ? "Signed in with a recovery code" : "Signed in";
    case "account.email_verified":
      return "Confirmed the email address";
    case "account.password_reset":
      return "Reset the password by email";
    case "account.password_changed":
      return "Changed the password";
    case "account.sessions_ended":
      return "Signed out the other devices";
    case "account.mfa_enabled":
      return "Turned on two-step sign-in";
    case "account.mfa_disabled":
      return "Turned off two-step sign-in";
    case "account.recovery_codes_replaced":
      return "Replaced the recovery codes";
    case "session.failed":
      return "Failed sign-in attempt";
    case "ci.token_created":
      return `Made the CI token ${detail.name}`;
    case "ci.token_revoked":
      return `Revoked the CI token ${detail.name}`;
    case "ci.audit_started":
      return `CI started an audit of ${detail.branch}`;
    case "workspace.renamed":
      return `Renamed the workspace to ${detail.name}`;
    case "member.invited":
      return `Invited ${detail.email} as ${detail.role}`;
    case "member.invitation_revoked":
      return `Withdrew the invitation to ${detail.email}`;
    case "member.joined":
      return `Joined the workspace as ${detail.role}`;
    case "member.role_changed":
      return `Changed a member from ${detail.before} to ${detail.after}`;
    case "member.removed":
      return `${detail.email} left or was removed from the workspace`;
    case "application.created":
      return `Created ${detail.name}`;
    case "application.updated":
      return `Updated ${detail.name}`;
    case "application.deleted":
      return `Deleted ${detail.name} and its files`;
    case "source.added":
      return `Added ${sourceLabel[detail.kind as SourceKind]} source ${detail.label}`;
    case "source.removed":
      return `Removed ${sourceLabel[detail.kind as SourceKind]} source ${detail.label}`;
    case "testing.authorized":
      return `Authorized active testing of ${detail.host} for ${detail.valid_days} days`;
    case "testing.revoked":
      return `Ended testing authorization for ${detail.host}`;
    case "audit.started":
      return "Started an audit";
    case "audit.cancelled":
      return "Cancelled an audit";
    default:
      return action;
  }
}

export const auditStateLabel = {
  queued: "Queued",
  running: "Running",
  complete: "Complete",
  failed: "Failed",
  cancelled: "Cancelled",
} as const;

export const auditStateTone = {
  queued: "neutral",
  running: "warn",
  complete: "good",
  failed: "bad",
  cancelled: "neutral",
} as const;

export const componentKindLabel = {
  page: "Page",
  service: "Service",
  endpoint: "Endpoint",
  datastore: "Datastore",
  external: "Third party",
} as const;

export const edgeKindLabel = {
  calls: "calls",
  uses: "uses",
  calls_external: "calls",
} as const;

export const severityTone = {
  critical: "bad",
  high: "bad",
  medium: "warn",
  low: "neutral",
  informational: "neutral",
} as const;

export const verificationLabel = {
  verified: "Confirmed",
  hypothesis: "Unconfirmed",
  disputed: "Disputed",
  refuted: "Ruled out",
} as const;

export const testStatusLabel: Record<TestStatus, string> = {
  passed: "Passed",
  failed: "Failed",
  partially_passed: "Partly passed",
  not_implemented: "Not implemented",
  blocked: "Could not run",
  not_tested: "Not tested",
};

export const testStatusTone = {
  passed: "good",
  failed: "bad",
  partially_passed: "warn",
  not_implemented: "bad",
  blocked: "warn",
  not_tested: "neutral",
} as const satisfies Record<TestStatus, string>;

export const basisLabel = {
  measured: "Measured",
  read_from_source: "Read from source",
  model_opinion: "Model opinion",
} as const;

export const featureClassLabel = {
  essential: "Essential",
  valuable: "Valuable",
  optional: "Optional",
  redundant: "Possibly redundant",
  unnecessary: "Possibly unnecessary",
  harmful: "Possibly harmful",
} as const;

export const decisionLabel = { keep: "Keep", remove: "Remove", unsure: "Not sure" } as const;

export const builderStateLabel = {
  planning: "Planning",
  plan_ready: "Plan ready",
  generating: "Writing code",
  ready: "Ready",
  changing: "Changing",
  failed: "Stopped",
} as const;

export const builderStateTone = {
  planning: "neutral",
  plan_ready: "warn",
  generating: "neutral",
  ready: "good",
  changing: "neutral",
  failed: "bad",
} as const;

export const versionKindLabel = { generated: "Written from the plan", change: "Change", restored: "Restored" } as const;

export const outcomeLabel = {
  resolved: "Resolved",
  not_resolved: "Not resolved",
  regressed: "Regressed",
  not_checked: "Not checked again",
} as const;

export const outcomeTone = { resolved: "good", not_resolved: "warn", regressed: "bad", not_checked: "neutral" } as const;

export const cycleStateLabel = { open: "Open", complete: "Complete", cancelled: "Cancelled" } as const;
