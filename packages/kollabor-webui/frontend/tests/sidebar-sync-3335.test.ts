import { describe, expect, it } from "vitest";
import { createDockSync, type DockSnapshot } from "@/components/shell/dock-sync";
import { readRooms, type Room } from "@/components/shell/agent-rooms";

const room: Room = {
  id: "room-" + "a".repeat(24), name: "Weekly", members: [
    { id: "a", instance: "a1", name: "Jade", gem: "jade", location: "/one" },
    { id: "b", name: "Opal", gem: "opal", device: "desk", network: "work", location: "/two" },
  ],
};
const seed = { pins: ["b", "a"], rows: [1, 1], rooms: [room] };
function fixture() {
  let state: DockSnapshot = { pins: [], rows: null, rooms: [], revision: 0 };
  const client = {
    read: async () => structuredClone(state),
    write: async (data: DockSnapshot) => {
      if (data.revision !== state.revision) throw Object.assign(new Error(), { status: 409 });
      state = structuredClone({
        ...data, revision: state.revision + 1,
        pins_removed: state.pins_removed || state.pins.some((key) => !data.pins.includes(key)),
        rooms_removed: state.rooms_removed || state.rooms.some((r) => !data.rooms.some((other) => r.id === other.id)),
      });
      return structuredClone(state);
    },
  };
  const connect = (existing = false) => createDockSync(client, () => existing ? seed : undefined, () => {});
  return { connect, client, revision: () => state.revision };
}

describe("Shared pins and room references", () => {
  it("imports only room references and fits old generated names to the room editor", () => {
    const legacy = {
      ...room, name: "A".repeat(90), draft: "private",
      members: [{ ...room.members[0], notes: "private" }, room.members[1]],
    };
    expect(readRooms(JSON.stringify([legacy]))).toEqual([{ ...room, name: "A".repeat(80) }]);
  });

  it("imports desktop data once even if an empty phone opened first", async () => {
    const { connect, revision } = fixture();
    const desktop = connect(true);
    const phone = connect();
    await phone.sync(0);
    expect(revision()).toBe(0);
    await desktop.sync(0);
    await phone.sync(revision());
    expect(phone.view()).toMatchObject(seed);
    await phone.edit({ rooms: [] });
    await desktop.sync(revision());
    expect(desktop.view().rooms).toEqual([]);
    const staleBrowser = connect(true);
    await staleBrowser.sync(revision());
    expect(staleBrowser.view().rooms).toEqual([]);
  });

  it("keeps chat streams attached during pin edits and remote renames", async () => {
    const { connect, revision } = fixture();
    const desktop = connect(true);
    const phone = connect();
    await desktop.sync(0);
    await phone.sync(revision());
    const active = phone.view().rooms[0];
    await desktop.edit({ pins: ["a"], rows: null });
    await phone.sync(revision());
    expect(phone.view().rooms[0]).toBe(active);
    await desktop.edit({ rooms: [{ ...room, name: "Renamed" }] });
    await phone.sync(revision());
    expect(phone.view().rooms[0].name).toBe("Renamed");
    expect(phone.view().rooms[0].members).toBe(active.members);
  });

  it("combines two concurrent desktop imports without replacing the primary or duplicating a room", async () => {
    const { connect, client, revision } = fixture();
    const other = { ...room, id: "room-" + "b".repeat(24), name: "Ops" };
    const second = createDockSync(client, () => ({
      pins: ["c", "b", "d", "e"], rows: [2, 2], rooms: [other, { ...room, name: "Old" }],
    }), () => {});
    const first = connect(true);
    await Promise.all([first.sync(0), second.sync(0)]);
    await first.sync(revision());
    expect(first.view()).toMatchObject({
      pins: ["b", "a", "c", "d", "e"], rows: [1, 1, 1, 2], rooms: [room, other],
    });
    expect(second.view().error).toBe("");
    expect(revision()).toBe(2);
  });

  it("brings over desktop rooms after phone pin edits without restoring unpinned agents", async () => {
    const { connect, revision } = fixture();
    const phone = connect();
    await phone.sync(0);
    await phone.edit({ pins: ["a", "b"], rows: [2] });
    await phone.edit({ pins: ["a"], rows: [1] });
    const desktop = connect(true);
    await desktop.sync(revision());
    expect(desktop.view()).toMatchObject({ pins: ["a"], rows: [1], rooms: [room] });
  });

  it("retries a failed import instead of silently accepting an empty sidebar", async () => {
    const { connect, client } = fixture();
    const desktop = connect(true);
    const write = client.write;
    client.write = async () => { throw new Error("offline"); };
    await desktop.sync(0);
    expect(desktop.view().error).toBeTruthy();
    client.write = write;
    await desktop.sync(0);
    expect(await client.read()).toMatchObject(seed);
    await desktop.sync(null);
    expect(desktop.view().error).toBeTruthy();
    await desktop.sync(1);
    expect(desktop.view().error).toBe("");
  });

  it("preserves a room rename and a pin edit made before the other client refreshes", async () => {
    const { connect, revision } = fixture();
    const desktop = connect(true);
    const phone = connect();
    await desktop.sync(0);
    await phone.sync(revision());
    await desktop.edit({ pins: ["a", "b"], rows: [2] });
    const renamed = { ...room, name: "Launch" };
    expect(await phone.edit(() => [renamed])).toBe(true);
    expect(phone.view()).toMatchObject({ pins: ["a", "b"], rows: [2], rooms: [renamed] });
    expect(await desktop.edit({ pins: ["a"], rows: null })).toBe(true);
    expect(desktop.view()).toMatchObject({ pins: ["a"], rows: null, rooms: [renamed] });
  });

  it("serializes rapid pins and refuses to restore a deleted room from a stale client", async () => {
    const { connect, revision } = fixture();
    const desktop = connect(true);
    const phone = connect();
    await desktop.sync(0);
    await phone.sync(revision());
    await desktop.edit({ rooms: [] });
    expect(await phone.edit({ rooms: [{ ...room, name: "Lost" }] })).toBe(false);
    expect(phone.view().rooms).toEqual([]);
    expect(phone.view().error).toBeTruthy();
    await Promise.all([phone.edit({pins: ["b"], rows: null}), phone.edit({pins: ["b", "c"], rows: [1, 1]})]);
    await desktop.sync(revision());
    expect(desktop.view()).toMatchObject({ pins: ["b", "c"], rows: [1, 1], rooms: [] });
  });

  it("ignores a slow poll and rolls back optimistic pins on a storage error", async () => {
    const { connect, client } = fixture();
    const desktop = connect(true);
    await desktop.sync(0);
    const old = await client.read();
    let release!: () => void;
    client.read = () => new Promise((resolve) => { release = () => resolve(old); });
    const poll = desktop.sync(2);
    await desktop.edit({ pins: ["a"], rows: null });
    release();
    await poll;
    expect(desktop.view().pins).toEqual(["a"]);
    client.write = async () => { throw new Error("Disk full"); };
    const save = desktop.edit({ pins: [], rows: null });
    expect(desktop.view().pins).toEqual([]);
    expect(await save).toBe(false);
    expect(desktop.view().pins).toEqual(["a"]);
    expect(desktop.view().error).toBeTruthy();
  });
});
