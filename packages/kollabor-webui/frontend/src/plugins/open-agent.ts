import type { Session } from "@/api";

/**
 * The chat of an agent that a plugin started, or null when it never shows up. A plugin names its agent by the run's
 * id; the list has the agent under its own, and gets a new one only after a few seconds.
 */
export async function waitForPluginAgent(
  id: string,
  list: () => Promise<Session[]>,
  stillWanted: () => boolean,
  timeoutMs = 20_000,
  everyMs = 700,
): Promise<string | null> {
  const end = Date.now() + timeoutMs;
  while (stillWanted()) {
    const listed = await list().catch(() => []);
    const found = listed.find((item) => item.plugin_session === id || item.session_id === id);
    if (found) return stillWanted() ? found.session_id : null;
    if (Date.now() >= end) return null;
    await new Promise((resolve) => setTimeout(resolve, everyMs));
  }
  return null;
}
