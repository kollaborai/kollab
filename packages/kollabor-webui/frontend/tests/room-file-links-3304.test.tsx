// @vitest-environment jsdom
// #3304: in a room, a file named by one agent opens from that agent's own folder.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const codeFetch = vi.hoisted(() => vi.fn());
const room = vi.hoisted(() => ({
  id: "room-000000000000000000000000", name: "Launch",
  members: [
    { id: "s1", name: "Jade", gem: "jade", location: "/one" },
    { id: "s2", name: "Opal", gem: "opal", location: "/two" },
  ],
}));
vi.mock("@/lib/code-fetch", () => ({ codeFetch, unwrapCodeData: (raw: { data: unknown }) => raw.data }));
vi.mock("@/chat-store", () => {
  const snapshot = { connection: "live", rows: [], inputs: {}, turns: {}, running: false, hasEarlier: false };
  return {
    LiveChatStore: class {
      subscribe = () => () => {};
      getSnapshot = () => snapshot;
      start() {}
      dispose() {}
    },
  };
});
vi.mock("@/components/shell/agent-rooms", async (original) => ({
  ...await original<typeof import("@/components/shell/agent-rooms")>(),
  roomLines: () => [
    { key: "a", input: "i", at: "1", author: 0, text: "Mine is `plan.md`." },
    { key: "b", input: "i", at: "2", author: 1, text: "Mine is [the plan](plan.md#L3).\n\n```\nplan.md\n```" },
  ],
  syncMembership: async () => {},
}));
vi.mock("@/chat-stream-parts", () => ({ RecoveredChatPart: () => null }));
vi.mock("@/components/agents/Avatar", () => ({ Avatar: () => null }));
vi.mock("@/components/shell/SessionPanel", () => ({ SessionPanel: () => null }));
vi.mock("@/components/shell/MobileDrawerHandles", () => ({ MobileDrawerHandles: () => null }));
vi.mock("@/components/shell/RoomComposer", () => ({ RoomComposer: () => null }));
vi.mock("@/components/shell/SidebarItemMenu", () => ({ ItemActionsMenu: () => null, SidebarItemMenu: () => null }));
vi.mock("@/components/ui/sidebar", () => ({ SidebarMenu: () => null, SidebarTrigger: () => null }));
vi.mock("@/components/shell/ShellHeader", () => ({ ShellHeader: () => null }));

import { useEditorStore } from "@/components/code/editor-store";
import { RoomChat } from "@/components/shell/AgentRooms";

const sessions = room.members.map((member) => ({ session_id: member.id, identity: member.gem, workspace: member.location }));
let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  codeFetch.mockImplementation(async (_url: string, _init: unknown, { sessionId }: { sessionId: string }) => {
    const folder = sessions.find((session) => session.session_id === sessionId)!.workspace;
    return { ok: true, json: async () => ({ data: { root: folder, files: { "plan.md": `${folder}/plan.md` } } }) };
  });
  useEditorStore.setState({ pendingOpen: null });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

test("each agent's file opens in that agent's session", async () => {
  const shown: string[] = [];
  const props = {
    api: { getSession: async (id: string) => sessions.find((session) => session.session_id === id) },
    room, sessions, agents: [], liveAgents: [], network: {}, onActivity: () => {}, profiles: [], refreshSignal: 0, SessionButton: () => null,
    renderViews: (target: { session_id: string }, view: string) => { shown.push(`${target.session_id}:${view}`); return null; },
  };
  await act(async () => root.render(<RoomChat {...(props as unknown as Parameters<typeof RoomChat>[0])} />));
  const links = () => [...host.querySelectorAll<HTMLElement>('[data-slot="file-link"]')];
  await vi.waitFor(() => expect(links().map((link) => link.textContent)).toEqual(["plan.md", "the plan"]));

  await act(async () => links()[1]!.click());
  expect(useEditorStore.getState().pendingOpen).toEqual({ sessionId: "s2", root: "/two", path: "/two/plan.md", line: 3 });
  expect(shown.at(-1)).toBe("s2:code");

  await act(async () => links()[0]!.click());
  expect(useEditorStore.getState().pendingOpen).toEqual({ sessionId: "s1", root: "/one", path: "/one/plan.md", line: undefined });
  expect(shown.at(-1)).toBe("s1:code");
});
