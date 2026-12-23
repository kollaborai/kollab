import { cloneElement, useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { AgentPoolEntry, EngineApi, Session } from "@/api";
import { LiveChatStore } from "@/chat-store";
import { Avatar } from "@/components/agents/Avatar";
import { Button } from "@/components/ui/button";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";
import { roomInput, roomLines, type Room, type RoomMember } from "./agent-rooms";
import { RoomEditor, type RoomActions } from "./AgentRoomSidebar";

type DeliveryFailure = { id: string; text: string; targets: number[]; hint: string };

function deliveryHint(results: PromiseSettledResult<void>[]) {
  const statuses = results.flatMap((r) => r.status === "rejected" ? [r.reason?.status] : []);
  if (statuses.includes(426)) return "Restart both agents on the latest version of Kollab.";
  if (statuses.includes(409)) return "Check both sessions. If an agent changed, create a new room.";
  if (statuses.includes(422)) return "Check the message and choose two different running agents.";
  if (statuses.includes(403)) return "Check your access to both agents.";
  return "Retry sends only to the agents listed here.";
}

function useMember(api: EngineApi, member: RoomMember) {
  const [store] = useState(() => new LiveChatStore(api, member.id));
  const [error, setError] = useState("");
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot);
  useEffect(() => {
    let current = true;
    // GET attaches an external or remote daemon through the same permission checks as opening a chat.
    void api.getSession(member.id).then((session) => {
      if (!current) return;
      if (session.session_id !== member.id || (session.identity && session.identity !== member.gem) ||
          (member.device && (session.device !== member.device || (session.network && member.network !== session.network)))) {
        setError("Session changed");
        return;
      }
      store.start();
    }, (reason) => { if (current) setError(String(reason)); });
    return () => { current = false; store.dispose(); };
  }, [store, api, member]);
  return { store, snapshot, error };
}

export function RoomChat({ api, room, sessions, agents, onUpdate, onClose, onForget, onSelect }: RoomActions & {
  api: EngineApi; room: Room; sessions: Session[]; agents: AgentPoolEntry[];
  onClose: () => void; onSelect: (id: string) => void;
}) {
  const first = useMember(api, room.members[0]);
  const second = useMember(api, room.members[1]);
  const peers = [first, second];
  const [text, setText] = useState("");
  const [renaming, setRenaming] = useState(false);
  const [sending, setSending] = useState(false);
  const [failed, setFailed] = useState<DeliveryFailure | null>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const messages = roomLines(room, peers.map((peer) => peer.snapshot));
  const last = messages.at(-1);
  const waiting = peers.flatMap(({ snapshot }, i) =>
    Object.values(snapshot.inputs).some((input) =>
      input.id.startsWith("web-" + room.id + "-") && input.state !== "ended"
    ) ? [room.members[i].name] : []);
  const command = text.trimStart().startsWith("/");
  useEffect(() => {
    if (follow.current && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [last?.key, last?.text]);
  const connections = room.members.map((member, i) => {
    const session = sessions.find((item) => item.session_id === member.id);
    if (!member.device && (!session || session.active === false || session.halted ||
      (member.instance && member.instance !== session.instance))) return "Unavailable";
    const peer = peers[i];
    return peer.error || (peer.snapshot.connection === "live" ? "" : peer.snapshot.connection);
  });
  const send = async (id: string, message: string, targets: number[]) => {
    if (sending || !message.trim() || targets.some((i) => connections[i])) return;
    setSending(true);
    follow.current = true;
    const results = await Promise.allSettled(targets.map((i) => peers[i].store.send({
      id, text: message, room_peer: room.members[1 - i].id,
    })));
    const missed = targets.filter((_, index) => results[index].status === "rejected");
    setFailed(missed.length ? { id, text: message, targets: missed, hint: deliveryHint(results) } : null);
    setSending(false);
  };
  const canSend = !failed && !sending && !command && !waiting.length && !!text.trim() && !connections.some(Boolean);
  const submit = () => {
    if (!canSend) return;
    void send(roomInput(room), text.trim(), [0, 1]);
    setText("");
  };
  const portrait = (member: RoomMember, size: number) => {
    const look = agents.find((agent) => agent.name === member.gem);
    return <Avatar gem={member.gem} where={member.device || member.location}
      folder={member.device ? undefined : member.location} avatar={look?.avatar} displayName={member.name}
      caste={look?.caste} color={look?.color} size={size} season="auto" live />;
  };
  return <section className="flex min-h-0 flex-1 flex-col" aria-label="Room">
    <div className="flex min-h-12 shrink-0 items-center gap-2 px-3">
      <SidebarTrigger />
      <h2 className="min-w-0 flex-1 truncate font-semibold">{room.name}</h2>
      <Button variant="ghost" size="sm" onClick={() => setRenaming(true)}>Edit Room</Button>
      <Button variant="ghost" size="sm" onClick={onClose}>Close</Button>
    </div>
    <div className="mx-auto flex w-full max-w-2xl justify-center gap-4 px-4">
      {room.members.map((member, i) => <button key={member.id} type="button" onClick={() => onSelect(member.id)}
        className="hover:bg-muted flex min-w-0 items-center gap-2 rounded-xl p-2 text-left" title={member.location}>
        {portrait(member, 50)}
        <span className="min-w-0"><strong className="block truncate text-sm">{member.name}</strong>
          <span className="text-muted-foreground block truncate text-xs first-letter:uppercase">{connections[i] || (peers[i].snapshot.running ? "Working" : "Connected")}</span>
        </span>
      </button>)}
    </div>
    <div ref={scroll} className="min-h-0 flex-1 overflow-y-auto" onScroll={({ currentTarget: el }) => {
      follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 72;
    }}>
      <div className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-5 py-6" role="log">
        {peers.some((peer) => peer.snapshot.hasEarlier) &&
          <Button variant="ghost" disabled={peers.some(({ snapshot }) => snapshot.olderStatus === "loading")}
            onClick={() => {
              follow.current = false;
              void Promise.allSettled(peers.map((peer) => peer.store.loadOlder()));
            }}>
            {peers.some(({ snapshot }) => snapshot.olderStatus === "failed") ? "Retry Earlier Messages" : "Earlier Messages"}
          </Button>}
        {!messages.length && <div className="mt-[12vh] grid justify-items-center gap-3 text-center">
          <div className="mb-5 flex -space-x-3">{portrait(room.members[0], 118)}{portrait(room.members[1], 118)}</div>
          <h3 className="max-w-full text-xl font-semibold break-words">{room.name}</h3>
          <p className="text-muted-foreground max-w-xs text-sm">Send a message to both agents. Each sees the other’s last reply on your next send.</p>
        </div>}
        {messages.map((line) => {
          const member = line.author === null ? null : room.members[line.author];
          return <article key={line.key} className={cn("min-w-0", !member && "bg-muted max-w-[90%] self-end rounded-2xl px-4 py-2.5")}>
            {member && <header className="mb-1 flex items-center gap-2 text-sm font-medium">{portrait(member, 38)}{member.name}
              <Button size="sm" variant="ghost" onClick={() => setText((prev) => prev + (prev ? "\n" : "") +
                member.name + " wrote:\n" + line.text.replace(/^/gm, "> ") + "\n\n")}>Quote</Button>
            </header>}
            <div className="text-sm leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere]">{line.text}</div>
            {!member && <span className="text-muted-foreground mt-1 block text-xs">
              {room.members.map((m, i) => {
                const state = peers[i].snapshot.inputs[line.input];
                const status = state?.outcome || state?.state || (failed?.id === line.input && failed.targets.includes(i) ? "unconfirmed" : "pending");
                return m.name + " · " + status;
              }).join("   /   ")}
            </span>}
          </article>;
        })}
      </div>
    </div>
    <div className="mx-auto w-full max-w-2xl shrink-0 px-4 pb-4">
      {failed && <div role="alert" className="mb-2 text-sm">
        Delivery unconfirmed for {failed.targets.map((i) => room.members[i].name).join(", ")}. {failed.hint}
        <Button size="sm" variant="ghost" disabled={sending || failed.targets.some((i) => !!connections[i])}
          onClick={() => void send(failed.id, failed.text, failed.targets)}>Retry</Button>
        <Button size="sm" variant="ghost" disabled={sending} onClick={() => setFailed(null)}>Dismiss</Button>
      </div>}
      {!failed && <div role="status" className="text-muted-foreground mb-1 px-2 text-xs empty:hidden">
        {command ? "Use a direct chat for slash commands." : sending ? "Sending…"
          : connections.some((state) => state === "outdated") ? "Restart outdated agents to use rooms."
          : connections.some(Boolean) ? "Both agents must be connected to send a message."
          : waiting.length ? "Waiting for " + waiting.join(" and ") + "…" : null}
      </div>}
      <form className="bg-muted/70 focus-within:bg-[color-mix(in_oklab,var(--foreground)_var(--focus-shade-strength),var(--muted))] flex items-end gap-2 rounded-2xl p-2" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <textarea aria-label="Message Both Agents" placeholder="Message both agents…" value={text}
          className="field-sizing-content max-h-40 min-h-10 min-w-0 flex-1 resize-none bg-transparent p-2 text-base outline-none"
          rows={1} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); }
          }} />
        <Button className="min-h-10 rounded-xl" disabled={!canSend}>Send</Button>
      </form>
    </div>
    {renaming && <RoomEditor room={room} onUpdate={onUpdate} onForget={onForget} onClose={() => setRenaming(false)} />}
  </section>;
}
