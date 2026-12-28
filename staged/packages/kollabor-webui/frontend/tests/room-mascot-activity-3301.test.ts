import { describe, expect, it } from "vitest";
import type { LiveAgent, Session } from "@/api";
import type { ChatSnapshot } from "@/chat-store";
import { roomMemberMotion } from "@/components/shell/agent-rooms";

const session: Session = { session_id: "a", identity: "jade", instance: "first", workspace: "/first" };
const snapshot: ChatSnapshot = {
  rows: [], inputs: {}, goalReplies: {}, running: false, connection: "live", hasEarlier: false, olderStatus: "complete",
};
const jade: LiveAgent = {
  name: "jade", agent_id: "first", project: "/first", state: "working",
  current_tool: { name: "file_read", type: "" }, current_task: "", solo: false,
};

describe("room member mascots", () => {
  it("uses the correct instance even when a different folder runs the same name", () => {
    const other = { ...jade, agent_id: "second", project: "/second", current_tool: { name: "terminal", type: "" } };
    expect(roomMemberMotion({ session, snapshot }, [other, jade], [])).toMatchObject({ activity: "reading", live: true });
    expect(roomMemberMotion({ session, snapshot }, [other], []).activity).toBeNull();
  });

  it("uses the remote handle on the right device and network without borrowing a local tool", () => {
    const remote = { ...session, device: "studio", network: "home" };
    const agent = { name: "jade", handle: "a", device: "studio", network: "home", state: "waiting" };
    const others = [{ ...agent, network: "work" }, { ...agent, device: "desk" }, { ...agent, handle: "b" }];
    expect(roomMemberMotion({ session: remote, snapshot }, [jade], others)).toMatchObject({ state: "idle", activity: null });
    expect(roomMemberMotion({ session: remote, snapshot }, [jade], [...others, agent]).state).toBe("waiting");
    const search = { ...agent, state: "working", current_tool: { name: "web_search", type: "" } };
    expect(roomMemberMotion({ session: remote, snapshot }, [jade], [search]).activity).toBe("searching");
  });

  it("stops a stale remote action when the agent or its network reports offline before the stream closes", () => {
    const remote = { ...session, device: "studio", network: "home" };
    const peer = { session: remote, snapshot: { ...snapshot, running: true } };
    const agent = { name: "jade", handle: "a", device: "studio", network: "home", state: "working" };
    const offline = { state: "offline", live: false, activity: null };
    expect(roomMemberMotion(peer, [], [{ ...agent, state: "offline" }])).toEqual(offline);
    expect(roomMemberMotion(peer, [], [agent], false)).toEqual(offline);
    expect(roomMemberMotion(peer, [], [agent], true)).toMatchObject({ state: "working", live: true });
    expect(roomMemberMotion({ session, snapshot }, [jade], [], false).activity).toBe("reading");
  });

  it("prefers the live stream to a stale tool and drops motion when the session goes away", () => {
    const speaking: ChatSnapshot = { ...snapshot, running: true, rows: [{
      id: "answer", turn_id: "t", kind: "reply", role: "assistant", status: "running", seq: 1,
      parts: [{ type: "text", text: "Private draft" }], created_at: "2026-01-01T00:00:00Z",
    }] };
    expect(roomMemberMotion({ session, snapshot: speaking }, [jade], [])).toEqual({
      state: "working", live: true, activity: "speaking",
    });
    expect(roomMemberMotion({ session: undefined, snapshot: speaking }, [jade], [])).toMatchObject({
      live: false, activity: null,
    });
  });
});
