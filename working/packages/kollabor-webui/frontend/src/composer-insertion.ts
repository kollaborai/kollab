/** Explicit, device- and session-scoped additions to a currently open draft. */
type Insert = (text: string) => void;
const targets = new Map<string, Insert>();
const key = (sessionId: string, device: string) => JSON.stringify([device, sessionId]);

export function registerComposerInsertion(sessionId: string, device: string, insert: Insert): () => void {
  const id = key(sessionId, device);
  targets.set(id, insert);
  return () => { if (targets.get(id) === insert) targets.delete(id); };
}

export function insertIntoComposer(sessionId: string, device: string, text: string): "inserted" | "not-open" | "too-large" | "failed" {
  if (text.length > 32000) return "too-large";
  const insert = targets.get(key(sessionId, device));
  if (!insert) return "not-open";
  try { insert(text); return "inserted"; } catch { return "failed"; }
}
