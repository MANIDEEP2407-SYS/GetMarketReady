import type { Capability } from "@/lib/types";

import { Badge } from "./ui";

export function CapabilityStatus({ capability }: { capability?: Capability }) {
  if (!capability) return <Badge>Status unknown</Badge>;
  return capability.status === "available" ? (
    <Badge tone="good">Available</Badge>
  ) : (
    <Badge>Planned, milestone {capability.milestone}</Badge>
  );
}
