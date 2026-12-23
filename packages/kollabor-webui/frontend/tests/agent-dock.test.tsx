import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Profile } from "@/api";
import type { ChatSnapshot } from "@/chat-store";
import { ProviderMark } from "@/components/icons/ProviderMark";
import { dockDefaults, placePin, providerKey, readDock } from "@/components/shell/agent-dock";
import { orderKey } from "@/components/shell/sidebar-order";
import { continueRoom, readRooms, roomInput, roomLines, type Room } from "@/components/shell/agent-rooms";
import { toRepository } from "@/chat-runtime";
import { queuedInputs } from "@/queue-state";
import type { ChatRow } from "@/chat-stream";

describe("agent dock", () => {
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
    expect(queuedInputs(rows, pending)).toEqual([{ id: input, text: "Help me" }]);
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
