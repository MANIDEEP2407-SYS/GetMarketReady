import type { ActivityEvent, Environment, RequirementKind, SourceKind } from "./types";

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
      return "Signed in";
    case "session.failed":
      return "Failed sign-in attempt";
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
    default:
      return action;
  }
}
