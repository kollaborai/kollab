import type { Room } from "./agent-rooms";
import { pinRows } from "./pin-rows";

type Pins = { pins: string[]; rows: number[] | null };
type Rooms = { rooms: Room[] };
export type DockContent = Pins & Rooms;
export type DockSnapshot = DockContent & { revision: number; pins_removed?: boolean; rooms_removed?: boolean };
type DockClient = {
  read(): Promise<DockSnapshot>;
  write(next: DockSnapshot): Promise<DockSnapshot>;
};
const empty: DockSnapshot = { revision: 0, pins: [], rows: null, rooms: [] };
const conflict = (reason: unknown) => (reason as { status?: number })?.status === 409;

// Preserve the shared primary, row breaks and names. Another desktop can
// contribute its missing entries until the first removal from each list.
function importFromBrowser(current: DockSnapshot, local: DockContent) {
  const keys = new Set(current.pins);
  const ids = new Set(current.rooms.map((room) => room.id));
  const extra = current.pins_removed ? [] : local.pins.filter((key) => !keys.has(key));
  const rooms = current.rooms_removed ? [] : local.rooms.filter((room) => !ids.has(room.id));
  if (!extra.length && !rooms.length) return current;
  let rows = current.rows;
  if (extra.length && (current.rows || local.rows)) {
    const kept = pinRows(current.pins, current.rows ?? "auto").map((row) => row.length);
    const added = pinRows(local.pins, local.rows ?? "auto")
      .map((row) => row.filter((key) => !keys.has(key)).length).filter(Boolean);
    rows = [...kept, ...added];
  }
  return { ...current, pins: [...current.pins, ...extra], rows, rooms: [...current.rooms, ...rooms] };
}

// A roster refresh or a pin change must not dispose the two active chat streams.
function reconcile(old: Room[], incoming: Room[]) {
  const previous = new Map(old.map((room) => [room.id, room]));
  return incoming.map((room) => {
    const match = previous.get(room.id);
    if (!match || JSON.stringify(match.members) !== JSON.stringify(room.members)) return room;
    return match.name === room.name ? match : { ...room, members: match.members };
  });
}

/** One writer per window. Use the engine revision to order changes between windows. */
export function createDockSync(
  client: DockClient,
  readExisting: () => DockContent | undefined,
  changed: () => void,
) {
  let saved = empty;
  let view = { ...empty, error: "", local: false };
  let loaded = false;
  let pending = 0;
  let generation = 0;
  let epoch = 0;
  let queue = Promise.resolve();
  const publish = (pins?: Pins, error = "") => {
    view = { ...saved, ...pins, error, local: false };
    changed();
  };
  const accept = (next: DockSnapshot) => {
    saved = { ...next, rooms: reconcile(saved.rooms, next.rooms) };
    loaded = true;
  };

  async function write(data: Pins | Rooms | DockContent) {
    const base = saved;
    const importing = "pins" in data && "rooms" in data;
    const apply = (current: DockSnapshot) => {
      const next = importing ? importFromBrowser(current, data) : { ...current, ...data };
      return next === current ? current : client.write(next);
    };
    try {
      return await apply(base);
    } catch (reason) {
      if (!conflict(reason)) throw reason;
      // Reapply a room edit over a pin change or vice versa, at most once.
      const latest = await client.read();
      accept(latest);
      if (importing) return apply(latest);
      if (("pins" in data && (JSON.stringify(base.pins) !== JSON.stringify(latest.pins) ||
            JSON.stringify(base.rows) !== JSON.stringify(latest.rows))) ||
          ("rooms" in data && JSON.stringify(base.rooms) !== JSON.stringify(latest.rooms))) throw reason;
      return apply(latest);
    }
  }

  function edit(patch: Pins | Rooms | DockContent | ((rooms: Room[]) => Room[])): Promise<boolean> {
    if (!loaded) {
      publish(undefined, "Waiting for the saved sidebar. Try again when connected.");
      return Promise.resolve(false);
    }
    // Pins follow the pointer immediately. Opening a new room or notifying its
    // members waits for the engine to accept the room definition.
    const ticket = ++generation;
    const batch = epoch;
    pending++;
    if ("pins" in patch && !("rooms" in patch)) publish({ pins: patch.pins, rows: patch.rows });
    const run = async () => {
      try {
        if (batch !== epoch) return false;
        const data = typeof patch === "function" ? { rooms: patch(saved.rooms) } : patch;
        accept(await write(data));
        if (ticket === generation) publish();
        else publish({ pins: view.pins, rows: view.rows });
        return true;
      } catch (reason) {
        // Later gestures were based on the rejected position. Never replay
        // them over a newer revision from another device.
        epoch++;
        if ("pins" in patch && "rooms" in patch) loaded = false;
        publish(undefined, conflict(reason)
          ? "The sidebar changed on another device. Check it and try again."
          : "Could not save pinned agents and rooms. Check the connection and try again.");
        return false;
      } finally {
        pending--;
      }
    };
    const result = queue.then(run);
    queue = result.then(() => {});
    return result;
  }

  async function sync(revision: number | null | undefined) {
    if (pending || (loaded && saved.revision === revision)) return;
    if (revision === undefined) {
      if (!loaded && !view.local) {
        view = { ...view, local: true };
        changed();
      }
      return;
    }
    if (revision === null) {
      ++generation;
      loaded = false;
      publish(undefined, "Could not read pinned agents and rooms. Your saved sidebar was preserved.");
      return;
    }
    const ticket = ++generation;
    try {
      const next = !loaded && revision === 0 ? empty : await client.read();
      if (ticket !== generation) return;
      const existing = !loaded && readExisting();
      accept(next);
      if (existing && (existing.pins.length || existing.rooms.length)) await edit(existing);
      else publish();
    } catch {
      if (ticket === generation) publish(undefined, "Could not load pinned agents and rooms. Reconnecting…");
    }
  }
  return { sync, edit, view: () => view };
}

export type SharedDock = DockContent & { error: string; edit: ReturnType<typeof createDockSync>["edit"] };
