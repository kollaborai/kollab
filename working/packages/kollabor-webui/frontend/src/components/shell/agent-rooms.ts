import { useState } from "react";
import type { EngineApi, LiveAgent, NetworkAgent, Session } from "@/api";
import type { ChatSnapshot, LiveStore } from "@/chat-store";
import type { SharedDock } from "./dock-sync";
import { isRoomInput, newInputId, type ChatRow } from "@/chat-stream";
import { presenceActivity, threadActivityOf } from "@/components/gems/activity";
import type { Activity } from "@/components/gems/gem-face";
import { liveAgentOf } from "./live-agent";

export type RoomMember = {
  id: string; name: string; gem: string; location: string; instance?: string; device?: string; network?: string;
};
export type Room = { id: string; name: string; members: [RoomMember, RoomMember] };
export type RoomActivity = ReadonlyMap<string, Activity | null>;
const roomKey = "kollab.sidebar.rooms";

/** Each member has its own stream. The roster supplies activity between stream updates.
 * A missing session means useMember could not verify a live attachment. */
export function roomMemberMotion(
  { session, snapshot }: { session: Session | undefined; snapshot: ChatSnapshot },
  liveAgents: readonly LiveAgent[],
  remoteAgents: readonly NetworkAgent[],
  networkLive = true,
) {
  const offline = { live: false, state: "offline", activity: null };
  if (!session || (session.device && !networkLive)) return offline;
  const presence = session.device
    ? remoteAgents.find((agent) => agent.handle === session.session_id && agent.device === session.device &&
        (!session.network || !agent.network || agent.network === session.network))
    : liveAgentOf(session, liveAgents);
  // A roster can report the loss before the open stream sees a disconnect.
  if (presence?.state === "offline") return offline;
  const activity = threadActivityOf(snapshot.rows, snapshot.inputs, snapshot.running, false);
  return {
    live: true,
    state: presence?.state || "idle",
    activity: activity ?? presenceActivity(presence?.current_tool),
  };
}

export function readRooms(raw: string | null): Room[] {
  try {
    const value = JSON.parse(raw || "[]");
    if (!Array.isArray(value)) return [];
    const valid: Room[] = value.filter((room) =>
      typeof room?.id === "string" && /^room-[a-f0-9]{24}$/.test(room.id) &&
      typeof room.name === "string" && room.name.trim() && Array.isArray(room.members) &&
      room.members.length === 2 && room.members.every((m: RoomMember) =>
        typeof m?.id === "string" && m.id && typeof m.name === "string" && typeof m.gem === "string" &&
        typeof m.location === "string" && [m.instance, m.device, m.network].every(
          (field) => field == null || typeof field === "string")) &&
      room.members[0].id !== room.members[1].id);
    // Local storage predates sharing. Only send the room identity and two
    // session references, even if an old entry contains additional fields.
    const member = ({ id, name, gem, location, instance, device, network }: RoomMember): RoomMember =>
      ({ id, name, gem, location, instance: instance || undefined, device: device || undefined, network: network || undefined });
    return valid.map(({ id, name, members }) => ({
      id, name: Array.from(name.trim()).slice(0, 80).join(""), members: [member(members[0]), member(members[1])],
    }));
  } catch { return []; }
}

export function localRooms() {
  try { return readRooms(localStorage.getItem(roomKey)); } catch { return []; }
}

// Keep join, rename and removal in order even when the user closes a
// room while its initial registration is still being acknowledged.
const membershipChanges = new Map<string, Promise<void>>();
export function syncMembership(api: EngineApi, room: Room, remove = false) {
  const previous = membershipChanges.get(room.id) ?? Promise.resolve();
  const change = previous.catch(() => {}).then(async () => {
    const results = await Promise.allSettled(room.members.map((member, i) =>
      api.request("/sessions/" + encodeURIComponent(member.id) + "/room-membership", {
        method: "POST",
        body: JSON.stringify({ room_id: room.id, name: remove ? null : room.name, peer: room.members[1 - i].id }),
      })));
    const failed = results.find((result) => result.status === "rejected");
    if (failed) throw failed.reason;
  }).finally(() => {
    if (membershipChanges.get(room.id) === change) membershipChanges.delete(room.id);
  });
  membershipChanges.set(room.id, change);
  return change;
}

export function useRooms(api: EngineApi, shared?: SharedDock) {
  const [local, setRooms] = useState(localRooms);
  const rooms = shared?.rooms ?? local;
  const [id, setId] = useState<string>();
  const [activity, setActivity] = useState<RoomActivity>();
  const save = (next: Room[]) => {
    setRooms(next);
    try { localStorage.setItem(roomKey, JSON.stringify(next)); } catch { /* Window only. */ }
  };
  const changeRooms = async (change: (rooms: Room[]) => Room[]) => {
    if (shared) return shared.edit(change);
    save(change(rooms));
    return true;
  };
  const select = (room: Room) => {
    if (!rooms.some((item) => item.id === room.id)) void changeRooms((list) => [room, ...list]);
    setId(room.id);
  };
  return {
    rooms, active: rooms.find((room) => room.id === id), select, setId, activity, setActivity,
    update: (room: Room) => {
      void changeRooms((list) => list.map((item) => item.id === room.id ? room : item)).then((saved) => {
        if (saved && room.id !== id) void syncMembership(api, room).catch(() => { /* Reconciled on open. */ });
      });
    },
    forget: async (roomId: string) => {
      const room = rooms.find((item) => item.id === roomId);
      if (!room || !await changeRooms((list) => list.filter((item) => item.id !== roomId))) return;
      void syncMembership(api, room, true).catch(() => { /* An offline session may be gone. */ });
      setId((current) => current === roomId ? undefined : current);
    },
  };
}

export const roomInput = (room: Room) => newInputId("web-" + room.id);

/** One key per human Send. The session and transcript survive closing the
 * room, but a viewer reading that history cannot start follow-ups. */
export function beginExchange(api: EngineApi, room: Room) {
  const key = newInputId("exchange");
  let released = false;
  return {
    key, deadline: Date.now() + 5 * 60_000,
    release() {
      if (released) return;
      released = true;
      for (const member of room.members) {
        void api.request("/sessions/" + encodeURIComponent(member.id) + "/room-stop", {
          method: "POST", body: JSON.stringify({ room_id: room.id, exchange: key }),
        }).catch(() => { /* Each daemon independently expires its key. */ });
      }
    },
  };
}

export type RoomLine = {
  key: string; at: string; author: number | null; text: string; input: string;
  images?: { sessionId: string; url: string }[];
};
const visibleText = (row: ChatRow) => row.parts.flatMap((part) => part.type === "text" ? [part.text] : []).join("\n");

export type RoomAnswer = { speaker: number; text: string; at: string };
const silence = (text: string) => !text.trim() || text.trim() === ".";

/** Only a local Send waits on stream events. Reopening a room, fetching
 * older messages or replaying a snapshot cannot start a conversation. */
export function waitForRoomAnswers(stores: LiveStore[], id: string, targets: number[], signal: AbortSignal) {
  return new Promise<RoomAnswer[] | null>((resolve) => {
    if (signal.aborted) return resolve(null);
    const finish = (answers: RoomAnswer[] | null) => {
      signal.removeEventListener("abort", stop);
      for (const unsubscribe of subscriptions) unsubscribe();
      resolve(answers);
    };
    const stop = () => finish(null);
    const check = () => {
      const snapshots = stores.map((store) => store.getSnapshot());
      if (snapshots.some((snapshot) => snapshot.connection !== "live")) return stop();
      const answers: RoomAnswer[] = [];
      for (const speaker of targets) {
        const snapshot = snapshots[speaker];
        const input = snapshot.inputs[id];
        if (input?.state !== "ended") return;
        const turn = input.turn_id && snapshot.turns?.[input.turn_id];
        if (input.outcome !== "completed" || !turn || turn.state !== "ended" ||
          turn.input_ids.length !== 1 || turn.input_ids[0] !== id) return stop();
        const replies = snapshot.rows.filter((row) => row.id === "room-post-" + id && row.turn_id === turn.turn_id && row.kind === "reply" &&
          row.role === "assistant" && row.status === "completed");
        const text = replies.map(visibleText).join("\n").trim();
        if (!silence(text)) answers.push({ speaker, text, at: replies[0].created_at });
      }
      finish(answers.sort((a, b) => a.at.localeCompare(b.at)));
    };
    const subscriptions = stores.map((store) => store.subscribe(check));
    signal.addEventListener("abort", stop, { once: true });
    check();
  });
}

/** Each new contribution invites its recipient once. If two contributions
 * from the same speaker are pending, the daemon supplies both together. */
export async function continueRoom(
  id: string,
  answers: RoomAnswer[],
  signal: AbortSignal,
  invite: (input: string, recipient: number) => Promise<RoomAnswer[] | null>,
) {
  const pending = new Map<number, string>();
  const seen = new Set<string>();
  const remember = (source: string, { speaker, text }: RoomAnswer) => {
    const key = text.normalize("NFKC").toLowerCase().replace(/[\p{P}\s]+/gu, " ").trim();
    if (!key || seen.has(key)) return false;
    seen.add(key);
    pending.set(speaker, source);
    return true;
  };
  for (const answer of answers) {
    if (!remember(id, answer)) return "repeated";
  }
  while (pending.size && !signal.aborted) {
    const [speaker, source] = pending.entries().next().value!;
    pending.delete(speaker);
    const [root, predecessor = "0"] = source.split("-reply-");
    const next = root + "-reply-" + (Number(predecessor) + 1);
    const contributions = await invite(next, 1 - speaker);
    if (!contributions) return "interrupted";
    for (const answer of contributions) {
      if (!remember(next, answer)) return "repeated";
    }
  }
  return "quiet";
}

/** Only human inputs with our exact room prefix and replies to exclusively room-owned turns.
 * The two independent sessions use the same client input ID for one shared message. */
export function roomLines(room: Room, snapshots: ChatSnapshot[]): RoomLine[] {
  const lines = new Map<string, RoomLine>();
  const prefix = "web-" + room.id + "-";
  const owns = (id: string) => id.startsWith(prefix) && isRoomInput(id);
  snapshots.forEach((snapshot, index) => {
    const turns = new Map<string, string>();
    for (const turn of Object.values(snapshot.turns ?? {})) {
      if (turn.input_ids.length === 1 && owns(turn.input_ids[0])) turns.set(turn.turn_id, turn.input_ids[0]);
    }
    for (const row of snapshot.rows) {
      if (row.kind === "input" && row.role === "user" && owns(row.id) && !row.id.includes("-reply-")) {
        // Only local image data and the originating member's protected queue references.
        const images = row.parts.flatMap((part) => part.type === "image" &&
          (/^data:image\/(png|jpeg|webp|gif);base64,/.test(part.url) || part.url.startsWith("kollab-queue-image:"))
          ? [{ sessionId: room.members[index].id, url: part.url }] : []);
        if (!lines.has(row.id)) lines.set(row.id, {
          key: row.id, input: row.id, at: row.created_at, author: null, text: visibleText(row),
          ...(images.length ? { images } : {}),
        });
      } else if (row.kind === "reply" && row.role === "assistant" && row.turn_id) {
        const input = turns.get(row.turn_id);
        const text = visibleText(row);
        if (!input || row.id !== "room-post-" + input || row.status !== "completed" || silence(text)) continue;
        const key = index + ":" + row.id;
        lines.set(key, { key, input, at: row.created_at, author: index, text });
      }
    }
  });
  return [...lines.values()].sort((a, b) => a.at.localeCompare(b.at));
}
