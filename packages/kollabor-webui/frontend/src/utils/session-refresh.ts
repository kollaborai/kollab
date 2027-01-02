/**
 * Keeps stale sessions-list responses from overwriting local session changes.
 *
 * A list request started before a profile Apply or session create can finish
 * later with old data. Writing that response would roll back local state.
 */
export function createSessionRefreshGate() {
  let changes = 0;
  return {
    /** Call when a list request starts. The returned check is true while no local session change has landed since. */
    startList(): () => boolean {
      const seen = changes;
      return () => seen === changes;
    },
    /** Call when a profile Apply succeeds. Every list started before it is stale. */
    recordApply(): void {
      changes += 1;
    },

    /** Call when a locally created session is upserted, so an older list cannot erase it. */
    recordCreate(): void {
      changes += 1;
    },
  };
}
