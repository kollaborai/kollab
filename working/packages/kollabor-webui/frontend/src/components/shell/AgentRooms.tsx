import { cloneElement, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { EditFilled } from "@aliimam/icons";
import type { AgentPoolEntry, EngineApi, Session } from "@/api";
import { LiveChatStore } from "@/chat-store";
import { newInputId } from "@/chat-stream";
import { Avatar } from "@/components/agents/Avatar";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { SidebarMenu, SidebarTrigger } from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";
import type { DockAgent } from "./AgentDock";
import { SidebarItemMenu } from "./SidebarItemMenu";
import { roomInput, roomLines, type Room, type RoomMember } from "./agent-rooms";

type Entries = Map<string, DockAgent>;
type RoomActions = { onUpdate: (room: Room) => void; onForget: (id: string) => void };
type RoomCommand = { room: Room; mode: "rename" | "remove" };
type DeliveryFailure = { id: string; text: string; targets: number[]; hint: string };

function deliveryHint(results: PromiseSettledResult<void>[]) {
  const statuses = results.flatMap((r) => r.status === "rejected" ? [r.reason?.status] : []);
  if (statuses.includes(426)) return "Restart both agents on the latest version of Kollab.";
  if (statuses.includes(409)) return "Check both sessions. If an agent changed, create a new room.";
  if (statuses.includes(422)) return "Check the message and choose two different running agents.";
  if (statuses.includes(403)) return "Check your access to both agents.";
  return "Retry sends only to the agents listed here.";
}

function RoomEditor({ room, mode = "edit", onUpdate, onForget, onClose }: RoomActions & {
  room: Room; mode?: RoomCommand["mode"] | "edit"; onClose: () => void;
}) {
  const [name, setName] = useState(room.name);
  const [confirm, setConfirm] = useState(mode === "remove");
  return <Dialog open onOpenChange={(value) => { if (!value) onClose(); }}>
    <DialogContent className="sm:max-w-sm">
      <DialogHeader>
        <DialogTitle>{confirm ? "Remove Room" : mode === "rename" ? "Rename Room" : "Edit Room"}</DialogTitle>
        <DialogDescription className="break-words">
          {confirm ? <>Remove “{room.name}” from the sidebar? Both agents and their chat histories will stay.</>
            : room.members.map((member) => member.name).join(" · ")}
        </DialogDescription>
      </DialogHeader>
      {confirm ? <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="destructive" onClick={() => { onForget(room.id); onClose(); }}>Confirm Removal</Button>
      </div> : <form className="grid gap-4" onSubmit={(event) => {
        event.preventDefault();
        if (!name.trim()) return;
        onUpdate({ ...room, name: name.trim() });
        onClose();
      }}>
        <Input aria-label="Room Name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        <div className="flex justify-between">
          {mode === "rename"
            ? <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
            : <Button type="button" variant="ghost" onClick={() => setConfirm(true)}>Remove Room</Button>}
          <Button type="submit" disabled={!name.trim()}>Save</Button>
        </div>
      </form>}
    </DialogContent>
  </Dialog>;
}

export function RoomList({ rooms, entries, activeId, open, onUpdate, onForget }: RoomActions & {
  rooms: Room[]; entries: Entries; activeId?: string; open: (room: Room) => void;
}) {
  const [editor, setEditor] = useState<RoomCommand>();
  if (!rooms.length) return null;
  const agents = new Map([...entries.values()].map((agent) => [agent.member?.id, agent]));
  return <section aria-label="Rooms" className="px-2">
    <h3 className="text-muted-foreground px-2 py-1 text-xs">Rooms</h3>
    <SidebarMenu>
      {rooms.map((room) => <SidebarItemMenu key={room.id} name={room.name} showOnHover={false}
        items={[{ label: "Rename Room", Icon: EditFilled, onSelect: () => setEditor({ room, mode: "rename" }) }]}
        remove={{ label: "Remove Room", onSelect: () => setEditor({ room, mode: "remove" }) }}>
        <button type="button" onClick={() => open(room)} aria-current={room.id === activeId || undefined}
          className={cn("dock-room hover:bg-sidebar-accent flex min-h-12 w-full items-center gap-3 rounded-lg p-2 pr-9 text-left", room.id === activeId && "text-highlight")}>
          <span className="flex shrink-0 -space-x-3" aria-hidden="true">
            {room.members.map((member) => {
              const agent = agents.get(member.id);
              return agent ? cloneElement(agent.avatar, { key: member.id, spot: "room", size: 38, maxScale: 1, animationPriority: "still" })
                : <Avatar key={member.id} gem={member.gem} where={member.device || member.location} size={38} live={false} />;
            })}
          </span>
          <span className="min-w-0 text-sm font-medium"><span className="block truncate">{room.name}</span>
            <span className="text-muted-foreground block truncate text-xs font-normal">{room.members.map((m) => m.name).join(" · ")}</span>
          </span>
        </button>
      </SidebarItemMenu>)}
    </SidebarMenu>
    {editor && <RoomEditor {...editor} onUpdate={onUpdate} onForget={onForget} onClose={() => setEditor(undefined)} />}
  </section>;
}

export function NewRoom({ entries, pair, onCreate, onClose }: {
  entries: Entries; pair: string[]; onCreate: (room: Room) => void; onClose: () => void;
}) {
  const [other, setOther] = useState(pair[1] || "");
  const [name, setName] = useState("");
  const left = entries.get(pair[0]);
  const right = entries.get(other);
  const choices = [...entries.values()].filter((item) => item.member && item.member.id !== left?.member?.id);
  const suggested = left && right ? left.name + " & " + right.name : "";
  const ready = left?.member && right?.member && left.member.id !== right.member.id;
  return <Dialog open onOpenChange={(value) => { if (!value) onClose(); }}>
    <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-sm">
      <DialogHeader><DialogTitle>New Room</DialogTitle>
        <DialogDescription>Each message goes to both existing chats. Each agent sees the other’s last room reply on your next send. Room messages stay off the Hub.</DialogDescription>
      </DialogHeader>
      <form className="grid min-w-0 gap-4" onSubmit={(event) => {
        event.preventDefault();
        if (ready && left.member && right.member) onCreate({
          id: newInputId("room"), name: name.trim() || suggested, members: [left.member, right.member],
        });
      }}>
        {[left, right].map((agent, i) => agent &&
          <div key={i} className="flex min-w-0 items-center gap-3">
            {cloneElement(agent.avatar, { size: 58, spot: "room-preview", maxScale: 1 })}
            <div className="min-w-0 text-sm"><strong>{agent.name}</strong>
              <p className="text-muted-foreground break-all text-xs">{agent.location}</p>
            </div>
          </div>)}
        <label className="grid min-w-0 gap-2 text-sm">Second Agent
          <select className="bg-muted h-11 w-full min-w-0 rounded-lg px-2" value={other} onChange={(e) => setOther(e.target.value)}>
            <option value="">Choose an agent</option>
            {choices.map((agent) => <option key={agent.key} value={agent.key}>{agent.name} · {agent.location}</option>)}
          </select>
        </label>
        <label className="grid gap-2 text-sm">Room Name
          <Input autoFocus maxLength={80} value={name} placeholder={suggested || "Room Name"} onChange={(e) => setName(e.target.value)} />
        </label>
        {(!choices.length || !left?.member) && <p role="status" className="text-sm">Open two running agents to create a room.</p>}
        <div className="flex justify-end gap-2"><Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button disabled={!ready}>Create Room</Button></div>
      </form>
    </DialogContent>
  </Dialog>;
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
