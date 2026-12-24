/**
 * The chat the page opens by itself on load: this engine's newest (an agent started
 * elsewhere opens on a click). There is none once the person has opened a chat or is
 * opening one: the restore never switches away from a pick.
 *
 * A phone starts no agents in a terminal, so it also opens one that was started there (#3369).
 */
export function chatToRestore<T extends { external?: boolean; device?: string | null }>(
  sessions: readonly T[],
  opened: boolean,
  phone = false,
): T | undefined {
  if (opened) return undefined;
  const newest = [...sessions].reverse();
  return newest.find((session) => !session.external) ??
    (phone ? newest.find((session) => !session.device) : undefined);
}
