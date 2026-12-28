import type { AgentPoolEntry } from "@/api";
import { roleDisplayName } from "@/components/panels/panel-model";

type AgentTypeSource = Pick<AgentPoolEntry, "agent_type" | "agent">;

function nonBlank(value?: string): string | undefined {
  const trimmed = value?.trim();
  return trimmed || undefined;
}

/** Prefer the bundle recorded on this session; roster entries are scoped by name. */
export function resolveSidebarAgentType(
  entry?: AgentTypeSource,
  sessionBundle?: string,
): string | undefined {
  const currentBundle = nonBlank(sessionBundle);
  if (currentBundle) return currentBundle;

  const entryType = nonBlank(entry?.agent_type) ?? nonBlank(entry?.agent);
  return entryType ?? (entry ? "default" : undefined);
}

/** Keep the same human-readable type in the hover card, search and accessible description. */
export function sidebarTypeName(type?: string, name?: string) {
  const id = nonBlank(type);
  return id ? roleDisplayName(id, nonBlank(name)) : undefined;
}
