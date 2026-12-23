import { useState } from "react";
import type { ChatSnapshot } from "@/chat-store";
import { newInputId, type ChatRow } from "@/chat-stream";

export type RoomMember = {
  id: string; name: string; gem: string; location: string; instance?: string; device?: string; network?: string;
};
export type Room = { id: string; name: string; members: [RoomMember, RoomMember] };
const roomKey = "kollab.sidebar.rooms";

export function readRooms(raw: string | null): Room[] {
  try {
    const value = JSON.parse(raw || "[]");
    return Array.isArray(value) ? value.filter((room) =>
      typeof room?.id === "string" && /^room-[a-f0-9]{24}$/.test(room.id) &&
      typeof room.name === "string" && room.name.trim() && Array.isArray(room.members) &&
      room.members.length === 2 && room.members.every((m: RoomMember) =>
        typeof m?.id === "string" && m.id && typeof m.name === "string" && typeof m.gem === "string" &&
        typeof m.location === "string" && (!m.device || typeof m.device === "string")) &&
      room.members[0].id !== room.members[1].id) : [];
  } catch { return []; }
}

export function useRooms() {
  const [rooms, setRooms] = useState(() => {
    try { return readRooms(localStorage.getItem(roomKey)); } catch { return []; }
  });
  const [id, setId] = useState<string>();
  const save = (next: Room[]) => {
    setRooms(next);
    try { localStorage.setItem(roomKey, JSON.stringify(next)); } catch { /* Window only. */ }
  };
  const select = (room: Room) => {
    if (!rooms.some((item) => item.id === room.id)) save([room, ...rooms]);
    setId(room.id);
  };
  return {
    rooms, active: rooms.find((room) => room.id === id), select, setId,
    update: (room: Room) => save(rooms.map((item) => item.id === room.id ? room : item)),
    forget: (roomId: string) => {
      save(rooms.filter((room) => room.id !== roomId));
      if (id === roomId) setId(undefined);
    },
  };
}

export const roomInput = (room: Room) => newInputId("web-" + room.id);

export type RoomLine = { key: string; at: string; author: number | null; text: string; input: string };
const visibleText = (row: ChatRow) => row.parts.flatMap((part) => part.type === "text" ? [part.text] : []).join("\n");

/** Only human inputs with our exact room prefix and replies to exclusively room-owned turns.
 * The two independent sessions use the same client input ID for one shared message. */
export function roomLines(room: Room, snapshots: ChatSnapshot[]): RoomLine[] {
  const lines = new Map<string, RoomLine>();
  const prefix = "web-" + room.id + "-";
  const owns = (id: string) => id.startsWith(prefix) && /^[a-f0-9]{24}$/.test(id.slice(prefix.length));
  snapshots.forEach((snapshot, index) => {
    const turns = new Map<string, string>();
    for (const turn of Object.values(snapshot.turns ?? {})) {
      if (turn.input_ids.length && turn.input_ids.every(owns)) turns.set(turn.turn_id, turn.input_ids[0]);
    }
    for (const row of snapshot.rows) {
      if (row.kind === "input" && row.role === "user" && owns(row.id)) {
        if (!lines.has(row.id)) lines.set(row.id, {
          key: row.id, input: row.id, at: row.created_at, author: null, text: visibleText(row),
        });
      } else if (row.kind === "reply" && row.role === "assistant" && row.turn_id) {
        const input = turns.get(row.turn_id);
        const text = visibleText(row);
        if (!input || !text) continue;
        const key = index + ":" + row.id;
        lines.set(key, { key, input, at: row.created_at, author: index, text });
      }
    }
  });
  return [...lines.values()].sort((a, b) => a.at.localeCompare(b.at));
}
