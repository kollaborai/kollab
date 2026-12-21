/** Fields for the existing session start path. An explicit Agent Type leaves an empty name to the engine. */
export function sessionAgentFields(
  pick: { agent?: string; identity?: string },
  fallback: { agent?: string; identity: string },
): { agent?: string; identity?: string } {
  return {
    agent: pick.agent ?? (pick.identity ? undefined : fallback.agent),
    identity: pick.agent ? pick.identity || undefined : pick.identity || fallback.identity || undefined,
  };
}
