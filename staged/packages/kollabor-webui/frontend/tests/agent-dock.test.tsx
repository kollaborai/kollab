import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Profile } from "@/api";
import type { ChatSnapshot } from "@/chat-store";
import { ProviderMark } from "@/components/icons/ProviderMark";
import { dockDefaults, placePin, providerKey, readDock } from "@/components/shell/agent-dock";
import { orderKey } from "@/components/shell/sidebar-order";
import { moveToRow, pinRows, resizeRows } from "@/components/shell/pin-rows";
import { continueRoom, readRooms, roomInput, roomLines, type Room } from "@/components/shell/agent-rooms";
import { toRepository } from "@/chat-runtime";
import { queuedInputs } from "@/queue-state";
import type { ChatRow } from "@/chat-stream";

describe("agent dock", () => {
  it("edits rows independently and keeps the chosen breaks across reload and unpin", () => {
    const pins = ["a", "b", "c", "d"];
    const balanced = pinRows(pins, "auto");
    expect(balanced).toEqual([["a", "b"], ["c", "d"]]);
    const single = pinRows(pins, 4);
    const split = moveToRow(single, "d", "b", "below");
    expect(split).toEqual([["a", "b", "c"], ["d"]]);
    expect(moveToRow(split, "c", "d", "before")).toEqual(balanced);
    const rows = moveToRow(balanced, "e", "a", "after");
    expect(rows).toEqual([["a", "e", "b"], ["c", "d"]]);
    const saved = readDock(JSON.stringify({ pins: rows.flat(), layout: [3, 2] }));
    expect(pinRows(saved.pins, saved.layout)).toEqual(rows);
    expect(resizeRows(saved.pins, saved.layout, "e", null)).toEqual([2, 2]);
    expect(resizeRows(saved.pins, saved.layout, "e", 0)).toEqual([3, 2]);
    expect(moveToRow(single, "e", "b", "before")).toEqual([["a", "e", "b", "c"], ["d"]]);
    for (const layout of [[0, 4], [3], [2, 1.5, .5], [5], "4", null]) {
      expect(readDock(JSON.stringify({ pins, layout })).layout).toBe("auto");
    }
  });

  it("keeps each key exactly once through every drop in mixed and full rows", () => {
    const base = [["a", "b", "c", "d"], ["e", "f"], ["g"]];
    for (const key of [...base.flat(), "incoming"]) for (const anchor of base.flat()) {
      for (const edge of ["before", "after", "below"] as const) {
        const next = moveToRow(base, key, anchor, edge);
        expect(next.every((row) => row.length > 0 && row.length <= 4)).toBe(true);
        expect(next.flat().filter((k) => k === key)).toEqual([key]);
        expect(next.flat().filter((k) => k !== key)).toEqual(base.flat().filter((k) => k !== key));
      }
    }
  });

  it("keeps provider marks and drops obsolete type symbol preferences", () => {
    expect(readDock("{").options).toEqual(dockDefaults);
    expect(readDock(null).options).toMatchObject({ names: true, providers: true, models: false });
    const saved = readDock(JSON.stringify({ options: { providers: false, names: 0, models: true, symbols: true }, pins: ["x", 3, null, "x"] }));
    expect(saved.options).not.toHaveProperty("symbols");
    expect(saved.pins).toEqual(["x"]);
    expect(saved.options).toMatchObject({ providers: false, names: true, models: true });
  });

  it("retains each folder and device separately when moving a pin to primary", () => {
    const a = orderKey("/ws", "koordinator");
    const b = orderKey("/other", "koordinator");
    const c = orderKey("/ws", "koordinator", ["remote", "net", "peer"]);
    const saved = [a, b, c];
    expect(placePin(saved, c, 0)).toEqual([c, a, b]);
    expect(placePin(saved, a, 2)).toEqual([b, c, a]);
    expect(saved).toEqual([a, b, c]);
  });

  it.each([
    [{ provider: "acp", profile: "codex-cli" }, "Codex"],
    [{ provider: "acp", harness: "Claude Code" }, "Claude"],
    [{ provider: "openrouter", profile: "codex-cli" }, "OpenRouter"],
    [{ provider: "openai_responses" }, "OpenAI"],
  ] as const)("uses the connected provider for %j", (session, name) => {
    const id = providerKey(session, []);
    expect(renderToStaticMarkup(<ProviderMark id={id} />)).toContain('alt="' + name + '"');
  });

  it("uses the ACP adapter for renamed profiles and leaves custom endpoints unbranded", () => {
    const profiles = [
      { name: "dev", provider: "acp", acp_adapter: "codex-acp" },
      { name: "local", provider: "openai", base_url: "http://localhost:9881" },
    ] as Profile[];
    expect(providerKey({ profile: "dev", provider: "acp" }, profiles)).toBe("codex-acp");
    expect(providerKey({ profile: "local", provider: "openai" }, profiles)).toBeUndefined();
    expect(providerKey({ provider: "openrouter", profile: "local" }, profiles)).toBe("openrouter");
  });

  it("keeps monochrome logos visible on the reversed hover surface", () => {
    expect(renderToStaticMarkup(<ProviderMark id="openrouter" inverse />)).toContain("invert dark:invert-0");
    expect(renderToStaticMarkup(<ProviderMark id="codex" inverse />)).not.toContain("invert");
  });
});

const room: Room = {
  id: "room-" + "a".repeat(24), name: "Reviews", members: [
    { id: "one", name: "Opal", gem: "opal", location: "/a" },
    { id: "two", name: "Opal", gem: "opal", location: "/b" },
  ],
};

describe("two-agent room", () => {
  it("rejects corrupt membership or ambiguous IDs before attaching to a session", () => {
    expect(readRooms(JSON.stringify([room]))).toEqual([room]);
    expect(readRooms(JSON.stringify([
      { ...room, members: [room.members[0], room.members[0]] },
      { ...room, members: [] }, { ...room, id: "room-" }, null,
    ]))).toEqual([]);
  });

  it("shows a shared input once, both replies, and no direct, mixed, tool or other-room rows", () => {
    const input = roomInput(room);
    const privateId = roomInput({ ...room, id: "room-" + "b".repeat(24) });
    const row = (id: string, kind: string, text: string, turn_id?: string) => ({
      id, kind, role: kind === "input" ? "user" : "assistant", turn_id, status: "completed",
      created_at: kind === "input" ? "2026-01-01" : "2026-01-02", parts: [{ type: "text", text }],
    });
    const snapshot = (answer: string) => ({
      turns: {
        one: { turn_id: "one", input_ids: [input] },
        two: { turn_id: "two", input_ids: [input, "private"] },
        three: { turn_id: "three", input_ids: [] },
      },
      rows: [
        row(input, "input", "hello"), row(privateId, "input", "elsewhere"),
        row("m", "reply", "mixed", "two"), row("other", "reply", "private", "three"),
        row("t", "tool", "tool", "one"), row("r", "reply", "private answer", "one"),
        row("room-post-" + input, "reply", answer, "one"), row("id", "reply", "unknown"),
      ],
    }) as unknown as ChatSnapshot;
    expect(roomLines(room, [snapshot("first"), snapshot("second")]).map((line) => [line.author, line.text]))
      .toEqual([[null, "hello"], [0, "first"], [1, "second"]]);
  });

  it("keeps real messages in solo chat, without showing room invitations, delivery tools or silent answers", () => {
    const input = roomInput(room);
    const peer = input + "-reply-1";
    const row = (id: string, kind: string, text: string, turn_id: string) => ({
      id, kind, role: kind === "input" ? "user" : "assistant", turn_id, status: "completed",
      parts: kind === "tool" ? [{ type: "tool-call", tool_name: text, tool_call_id: id, args: {} }] : [{ type: "text", text }],
    } as ChatRow);
    const turns = Object.fromEntries([input, peer, "solo"].map((id) =>
      [id, { turn_id: id, state: "ended" as const, input_ids: [id] }]));
    const rows = [
      row(input, "input", "Help me", input), row("private", "reply", "My private suggestion", input),
      row(peer, "input", "Room activity", peer), row("acp", "tool", "mcp.kollab-hub.room_reply", peer),
      row("native", "tool", "room_reply", peer), row("silent", "reply", ".", peer),
      row("real", "tool", "read_file", peer), row("period", "reply", ".", "solo"),
    ];
    expect(toRepository(rows, turns).messages.map((item) => item.message.id))
      .toEqual([input, "private", "real", "period"]);
    const pending = Object.fromEntries([input, peer].map((id) => [id, { id, state: "queued" as const, turn_id: null }]));
    expect(queuedInputs(rows, pending)).toEqual([{ id: input, text: "Help me", hasImage: false, editable: true }]);
  });

  it("invites only on a new post, with no turn budget, then stops when the recipient stays quiet", async () => {
    const input = roomInput(room);
    const answer = (speaker: number, text: string) => ({ speaker, text, at: "" });
    let count = 0;
    const result = await continueRoom(input, [answer(0, "A"), answer(1, "B")], new AbortController().signal,
      async (id, recipient) => {
        expect(id).toBe(input + "-reply-" + ++count);
        expect(recipient).toBe(count % 2);
        return count < 20 ? [answer(recipient, String(count))] : [];
      });
    expect([result, count]).toEqual(["quiet", 20]);
  });

  it("disarms a repeated message or a stopped exchange without issuing another invitation", async () => {
    const controller = new AbortController();
    const answer = { speaker: 0, text: "Agreed.", at: "" };
    let invitations = 0;
    const run = () => continueRoom(roomInput(room), [answer], controller.signal, async () => {
      invitations++;
      return [{ ...answer, speaker: 1, text: "AGREED!" }];
    });
    expect(await run()).toBe("repeated");
    controller.abort();
    expect(await run()).toBe("quiet");
    expect(invitations).toBe(1);
  });
});
