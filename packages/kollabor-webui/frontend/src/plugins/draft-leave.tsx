import { useEffect, useRef, useSyncExternalStore } from "react";

/** A single active, locally approved draft view may report only a dirty boolean.
 * The host never receives editor contents, a callback to run plugin code, or storage.
 */
type Owner = { key: symbol; valid: () => boolean };
type Request = { owner: Owner; resolve: (allow: boolean) => void };
let active: Owner | null = null;
let pending: Request | null = null;
const listeners = new Set<() => void>();
const emit = () => { for (const listener of listeners) listener(); };
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
const snapshot = () => pending !== null;

export function reportDraftDirty(key: symbol, dirty: boolean, valid: () => boolean): boolean {
  if (typeof dirty !== "boolean" || !valid()) return false;
  if (!dirty) {
    clearDraftOwner(key);
    return true;
  }
  if (active?.key === key) return true;
  // A stale owner cannot displace a valid mounted local view.
  if (active && active.valid()) return false;
  active = { key, valid };
  return true;
}

export function clearDraftOwner(key: symbol): void {
  if (active?.key === key) active = null;
  if (pending?.owner.key === key) {
    const request = pending;
    pending = null;
    request.resolve(false);
    emit();
  }
}

export function requestDraftLeave(): boolean | Promise<boolean> {
  if (!active) return true;
  if (!active.valid()) {
    clearDraftOwner(active.key);
    return true;
  }
  if (pending) return false;
  const owner = active;
  return new Promise(resolve => {
    pending = {owner,resolve};
    emit();
  });
}

export function resolveDraftLeave(discard: boolean): void {
  if (!pending) return;
  const request = pending;
  pending = null;
  // The decision is bound to the requesting mounted scope; revoked/unmounted
  // owner cannot authorize navigation against an unrelated replacement.
  request.resolve(discard && request.owner.valid() && active?.key === request.owner.key);
  emit();
}

export function withDraftLeave(operation: () => void): void {
  const decision = requestDraftLeave();
  if (typeof decision === "boolean") { if (decision) operation(); }
  else void decision.then(allowed => { if (allowed) operation(); });
}

export function DraftLeaveHost() {
  const shown = useSyncExternalStore(subscribe,snapshot,snapshot);
  const ref = useRef<HTMLDialogElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (shown && dialog) {
      dialog.showModal();
      keep.current?.focus();
      return () => { if (dialog.open) dialog.close(); };
    }
  },[shown]);
  if (!shown) return null;
  return <dialog ref={ref} aria-labelledby="host-draft-leave-title"
    className="bg-card text-foreground border-border max-w-[min(90vw,32rem)] rounded-xl border p-5 backdrop:bg-black/70"
    onCancel={event=>{event.preventDefault();resolveDraftLeave(false);}}>
    <h2 id="host-draft-leave-title" className="text-lg font-semibold">Leave unsaved author draft?</h2>
    <p className="my-3 text-sm">This Kollab view has unsaved draft text. Leaving discards those unsaved edits. Saved revisions and the original manuscript stay unchanged.</p>
    <div className="flex flex-wrap justify-end gap-2">
      <button ref={keep} className="bg-primary text-primary-foreground rounded-md px-3 py-2" onClick={()=>resolveDraftLeave(false)}>Keep editing</button>
      <button className="bg-muted text-foreground rounded-md px-3 py-2" onClick={()=>resolveDraftLeave(true)}>Discard and leave</button>
    </div>
  </dialog>;
}
