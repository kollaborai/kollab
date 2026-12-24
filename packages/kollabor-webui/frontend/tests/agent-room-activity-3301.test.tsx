// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

const data = vi.hoisted(() => ({ snapshots: {} as Record<string, any>, listeners: {} as Record<string, () => void> }));
vi.mock("@/chat-store", () => ({ LiveChatStore: class {
  id: string;
  constructor(_api: unknown, id: string) { this.id = id; }
  subscribe = (fn: () => void) => { data.listeners[this.id] = fn; return () => {}; };
  getSnapshot = () => data.snapshots[this.id];
  start() {} dispose() {}
} }));
vi.mock("@/components/agents/Avatar", () => ({ Avatar: (p: any) => <span data-gem={p.gem} data-activity={p.activity ?? "none"} data-state={p.state ?? "none"} /> }));
vi.mock("@/components/ui/sidebar", () => ({ SidebarMenu: ({ children }: any) => <div>{children}</div>, SidebarTrigger: () => null }));
vi.mock("@/components/shell/SessionPanel", () => ({ SessionPanel: ({ room }: any) => <aside>{room.picker}</aside> }));
vi.mock("@/components/shell/RoomComposer", () => ({ RoomComposer: ({ leading }: any) => <div>{leading}</div> }));
vi.mock("@/components/shell/ShellHeader", () => ({ ShellHeader: ({ children }: any) => <header>{children}</header> }));
vi.mock("@/components/shell/MobileDrawerHandles", () => ({ MobileDrawerHandles: () => null }));
import { RoomChat } from "@/components/shell/AgentRooms";
(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
let root: ReturnType<typeof createRoot> | undefined;
afterEach(() => { act(() => root?.unmount()); document.body.innerHTML = ""; });
const room = { id: "room-aaaaaaaaaaaaaaaaaaaaaaaa", name: "Room", members: [
  { id: "one", name: "One", gem: "jade", location: "" },
  { id: "two", name: "Two", gem: "ruby", location: "" },
] };
const history = { id: "web-room-aaaaaaaaaaaaaaaaaaaaaaaa-bbbbbbbbbbbbbbbbbbbbbbbb", kind: "input", role: "user", parts: [{ type: "text", text: "Hello" }], created_at: "2026-01-01" };
function snapshot(tool: string | null) {
  return { connection: "live", rows: [history, ...(tool ? [{ id: "r", kind: "reply", role: "assistant", parts: [{ type: "tool-call", tool_name: tool, tool_call_id: "t" }] }] : [])], inputs: {}, turns: {}, running: !!tool, hasEarlier: false, olderStatus: "idle" };
}
it("shows each member's live activity in the composer and controls independently", async () => {
  data.snapshots = { one: snapshot("terminal"), two: snapshot("file_read") };
  const sessions = room.members.map((m) => ({ session_id: m.id, identity: m.gem, active: true }));
  const api = { getSession: async (id: string) => sessions.find((s) => s.session_id === id), request: async () => ({}) };
  const container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container);
  await act(async () => { root!.render(<RoomChat {...({ api, room, sessions, agents: [], profiles: [], refreshSignal: 0, onUpdate() {}, onClose() {}, onForget() {}, onSelect() {}, onSessionUpdated() {}, onOpenSettings() {}, renderViews: () => null, SessionButton: () => null } as any)} />); });
  const activity = (selector: string, gem: string) => container.querySelector(`${selector} [data-gem="${gem}"]`)?.getAttribute("data-activity");
  expect(activity('[aria-label="Open One chat"]', "jade")).toBe("typing");
  expect(activity('[aria-label="Open Two chat"]', "ruby")).toBe("reading");
  expect(activity('[aria-label="Controls for One"]', "jade")).toBe("typing");
  expect(activity('[aria-label="Controls for Two"]', "ruby")).toBe("reading");
  await act(async () => { data.snapshots.one = snapshot(null); data.snapshots.two = snapshot("terminal"); data.listeners.one(); data.listeners.two(); });
  expect(activity('[aria-label="Open One chat"]', "jade")).toBe("none");
  expect(activity('[aria-label="Open Two chat"]', "ruby")).toBe("typing");
});
