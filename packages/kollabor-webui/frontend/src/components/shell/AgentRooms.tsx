import { cloneElement, memo, type ComponentType, type ReactNode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import Markdown from "react-markdown";
import { CloseCircleFilled, EditFilled, MoreFilled } from "@aliimam/icons";
import type { AgentNetwork, AgentPoolEntry, EngineApi, LiveAgent, Profile, Session } from "@/api";
import { networkOf } from "./agent-network";
import { LiveChatStore } from "@/chat-store";
import { newInputId, type InputRequest } from "@/chat-stream";
import { Avatar } from "@/components/agents/Avatar";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { SidebarMenu, SidebarTrigger } from "@/components/ui/sidebar";
import { FileAnchor, FileLink, FileLinksContext, fileUrlTransform, useFileLinks } from "@/components/code/file-links";
import { cn } from "@/lib/utils";
import { RecoveredChatPart } from "@/chat-stream-parts";
import { SessionPanel, type SessionView } from "./SessionPanel";
import { ShellHeader } from "./ShellHeader";
import { MobileDrawerHandles } from "./MobileDrawerHandles";
import { RoomComposer } from "./RoomComposer";
import { VoiceSetupRing } from "@/voice/setup-ring";
import type { DockAgent } from "./AgentDock";
import { ItemActionsMenu, SidebarItemMenu } from "./SidebarItemMenu";
import { beginExchange, continueRoom, roomInput, roomLines, roomMemberMotion, syncMembership, waitForRoomAnswers, type Room, type RoomActivity, type RoomMember } from "./agent-rooms";

type Entries = Map<string, DockAgent>;
type RoomActions = { onUpdate: (room: Room) => void; onForget: (id: string) => void };
type RoomCommand = { room: Room; mode: "rename" | "remove" };
type DeliveryFailure = Pick<InputRequest, "id" | "text" | "attachments"> & { targets: number[]; hint: string };

// Room posts may contain Markdown. Never load embedded media from a peer.
const RoomAnswerText = memo(function RoomAnswerText({ text }: { text: string }) {
  return <div className="space-y-2 text-sm leading-relaxed [overflow-wrap:anywhere] [&_ol]:list-decimal [&_ol]:pl-5 [&_pre]:overflow-auto [&_ul]:list-disc [&_ul]:pl-5">
    <Markdown skipHtml urlTransform={fileUrlTransform} components={{ img: ({ alt }) => alt ?? null,
      a: ({ children, href }) => <FileAnchor className="underline" href={href} target="_blank" rel="noopener noreferrer">{children}</FileAnchor>,
      // A code block's text ends with a line break, so only inline code reads as a file name.
      code: ({ children, className }) => <FileLink name={children}><code className={className}>{children}</code></FileLink>,
    }}>{text}</Markdown>
  </div>;
});

function deliveryHint(results: PromiseSettledResult<void>[]) {
  const statuses = results.flatMap((r) => r.status === "rejected" ? [r.reason?.status] : []);
  if (statuses.includes(426)) return "Restart both agents on the latest version of Kollab.";
  if (statuses.includes(409)) return "Check both sessions. If an agent changed, create a new room.";
  if (statuses.includes(422)) return "Check the message and choose two different running agents.";
  if (statuses.includes(403)) return "Check your access to both agents.";
  return "Retry sends only to the agents listed here.";
}

function roomCommands(room: Room, open: (command: RoomCommand) => void) {
  return {
    items: [{ label: "Rename Room", Icon: EditFilled, onSelect: () => open({ room, mode: "rename" }) }],
    remove: { label: "Remove Room", onSelect: () => open({ room, mode: "remove" }) },
  };
}

function RoomEditor({ room, mode, onUpdate, onForget, onClose }: RoomActions & RoomCommand & {
  onClose: () => void;
}) {
  const [name, setName] = useState(room.name);
  const confirm = mode === "remove";
  return <Dialog open onOpenChange={(value) => { if (!value) onClose(); }}>
    <DialogContent className="sm:max-w-sm">
      <DialogHeader>
        <DialogTitle>{confirm ? "Remove Room" : "Rename Room"}</DialogTitle>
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
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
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
      {rooms.map((room) => <SidebarItemMenu key={room.id} name={room.name} showOnHover={false} {...roomCommands(room, setEditor)}>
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
  const suggested = left && right ? Array.from(left.name + " & " + right.name).slice(0, 80).join("") : "";
  const ready = left?.member && right?.member && left.member.id !== right.member.id;
  return <Dialog open onOpenChange={(value) => { if (!value) onClose(); }}>
    <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-sm">
      <DialogHeader><DialogTitle>New Room</DialogTitle>
        <DialogDescription>Both agents keep their existing sessions and decide when to reply. Room messages stay off the Hub.</DialogDescription>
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

function matchesMember(session: Session, member: RoomMember) {
  return session.session_id === member.id && (!session.identity || session.identity === member.gem)
    && (!member.instance || !session.instance || session.instance === member.instance)
    && (session.device || "") === (member.device || "")
    && (!member.device || !session.network || member.network === session.network);
}

function useMember(api: EngineApi, member: RoomMember, sessions: Session[]) {
  const [attached, setAttached] = useState<Session>();
  const [store] = useState(() => new LiveChatStore(api, member.id));
  const [error, setError] = useState("");
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot);
  useEffect(() => {
    let current = true;
    // GET attaches an external or remote daemon through the same permission checks as opening a chat.
    void api.getSession(member.id).then((session) => {
      if (!current) return;
      if (!matchesMember(session, member)) {
        setError("Session changed");
        return;
      }
      setAttached(session);
      store.start();
    }, (reason) => { if (current) setError(String(reason)); });
    return () => { current = false; store.dispose(); };
  }, [store, api, member]);
  const current = sessions.find((item) => item.session_id === member.id) ?? (member.device ? attached : undefined);
  // The detail response omits instance. Require an exact match on the live roster.
  const session = attached && current && matchesMember(current, member) &&
    (!member.instance || current.instance === member.instance) &&
    current.active !== false && !current.halted && !error && snapshot.connection === "live" ? current : undefined;
  return { store, snapshot, error, session, setAttached };
}

export function RoomChat({
  api, room, sessions, agents, liveAgents, network, onActivity, onUpdate, onClose, onForget, onSelect,
  profiles, refreshSignal, onSessionUpdated, onOpenSettings, onManageProviders, renderViews, SessionButton,
}: RoomActions & {
  api: EngineApi; room: Room; sessions: Session[]; agents: AgentPoolEntry[];
  liveAgents: LiveAgent[]; network: AgentNetwork;
  onActivity: (activity: RoomActivity | undefined) => void;
  onClose: () => void; onSelect: (id: string) => void;
  profiles: Profile[]; refreshSignal: number;
  onSessionUpdated: (session: Session) => void; onOpenSettings: (session: Session) => void; onManageProviders: () => void;
  renderViews: (target: Session, view: SessionView, setView: (view: SessionView) => void) => ReactNode;
  SessionButton: ComponentType<{ onClick: () => void }>;
}) {
  const first = useMember(api, room.members[0], sessions);
  const second = useMember(api, room.members[1], sessions);
  const peers = [first, second];
  const motion = peers.map((peer) => {
    const route = peer.session?.device ? networkOf(network, peer.session.session_id) : null;
    return roomMemberMotion(peer, liveAgents, route?.agents ?? [], network.live !== false && route?.live !== false);
  });
  // Presence can lag behind a room turn. Only share changes of action, never private rows or tokens.
  const firstAction = first.snapshot.running ? motion[0].activity : null;
  const secondAction = second.snapshot.running ? motion[1].activity : null;
  useEffect(() => {
    onActivity(new Map([[room.members[0].id, firstAction], [room.members[1].id, secondAction]]));
    return () => onActivity(undefined);
  }, [room, firstAction, secondAction, onActivity]);
  const [selected, setSelected] = useState(0);
  const [view, setView] = useState<SessionView>("chat");
  const [sheet, setSheet] = useState(false);
  const [status, setStatus] = useState("");
  const target = peers[selected].session;
  // Each agent's messages open files from that agent's own folder.
  const showFiles = (member: number) => { setSelected(member); setView("code"); };
  const fileLinks = [
    useFileLinks({ sessionId: room.members[0].id, workspace: first.session?.workspace ?? "",
      running: first.snapshot.running, onShow: () => showFiles(0) }),
    useFileLinks({ sessionId: room.members[1].id, workspace: second.session?.workspace ?? "",
      running: second.snapshot.running, onShow: () => showFiles(1) }),
  ];
  const shown = !target || (!target.workspace && ["code", "git", "terminal"].includes(view)) ? "chat" : view;
  const supportsImages = peers.every(({ session }) => session && (
    session.supports_vision ?? profiles.find((p) => p.name === session.profile)?.supports_vision ?? true
  ));
  const [editor, setEditor] = useState<RoomCommand>();
  const exchange = useRef<AbortController | null>(null);
  const grant = useRef<ReturnType<typeof beginExchange> | null>(null);
  const disarm = () => {
    grant.current?.release();
    grant.current = null;
  };
  const [active, setActive] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => () => {
    exchange.current?.abort();
    disarm();
    exchange.current = null;
  }, []);
  const [failed, setFailed] = useState<DeliveryFailure | null>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const messages = roomLines(room, peers.map((peer) => peer.snapshot));
  const last = messages.at(-1);
  const waiting = peers.flatMap(({ snapshot }, i) =>
    Object.values(snapshot.inputs).some((input) =>
      input.id.startsWith("web-" + room.id + "-") && input.state !== "ended"
    ) ? [room.members[i].name] : []);
  useEffect(() => {
    if (follow.current && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [last?.key, last?.text]);
  const connections = peers.map(({ session, error, snapshot }) =>
    session ? "" : error || (snapshot.connection === "live" ? "Unavailable" : snapshot.connection));
  const connected = !connections.some(Boolean);
  const [joined, setJoined] = useState<Room>();
  const [joinError, setJoinError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setJoined(undefined);
    setJoinError("");
    if (!connected) {
      exchange.current?.abort();
      return;
    }
    let current = true;
    void syncMembership(api, room).then(() => {
      if (current) setJoined(room);
    }, (error) => {
      if (current) setJoinError(error?.status === 426 ? "Restart both agents to use rooms." : "Could not join both agents.");
    });
    return () => { current = false; };
  }, [api, room, connected, attempt]);
  const send = async (id: string, message: string, targets: number[], attachments?: InputRequest["attachments"]) => {
    if (exchange.current || (!message.trim() && !attachments?.length) || joined !== room || !connected) return;
    grant.current ??= beginExchange(api, room);
    const { key, deadline } = grant.current;
    if (Date.now() >= deadline) {
      disarm();
      setFailed(null);
      setNotice("Conversation paused after five minutes. Send a message to continue.");
      return;
    }
    const controller = new AbortController();
    exchange.current = controller;
    const { signal } = controller;
    signal.addEventListener("abort", disarm, { once: true });
    let retryable = false;
    const timeout = setTimeout(() => controller.abort("timeout"), deadline - Date.now());
    setActive(true);
    setFailed(null);
    setNotice("");
    follow.current = true;
    const deliver = async (input: string, body: string, recipients: number[]) => {
      const images = input === id ? attachments : undefined;
      const results = await Promise.allSettled(recipients.map((i) => peers[i].store.send({
        id: input, text: body, attachments: images, room_peer: room.members[1 - i].id, room_exchange: key,
      })));
      if (exchange.current !== controller || signal.aborted) return null;
      const missed = recipients.filter((_, index) => results[index].status === "rejected");
      if (missed.length) {
        retryable = true;
        setFailed({ id: input, text: body, attachments: images, targets: missed, hint: deliveryHint(results) });
        return null;
      }
      const speakers = input.includes("-reply-") ? recipients : [0, 1];
      return waitForRoomAnswers(peers.map((peer) => peer.store), input, speakers, signal);
    };
    try {
      const answers = await deliver(id, message, targets);
      const result = answers && await continueRoom(id, answers, signal, (next, recipient) => {
        if (Date.now() >= deadline) controller.abort("timeout");
        if (signal.aborted || peers.some((peer) => peer.store.getSnapshot().connection !== "live")) {
          return Promise.resolve(null);
        }
        return deliver(next, "Room follow-up", [recipient]);
      });
      if (exchange.current !== controller) return;
      if (signal.reason === "timeout") setNotice("Conversation paused after five minutes. Send a message to continue.");
      else if (signal.aborted) setNotice("Stopped. Anything already in progress can finish.");
      else if (result === "repeated") setNotice("Paused because the conversation was repeating.");
      else if (result !== "quiet") setNotice("Conversation interrupted. Check both agents.");
    } finally {
      clearTimeout(timeout);
      signal.removeEventListener("abort", disarm);
      if (exchange.current === controller) {
        if (!retryable) disarm();
        exchange.current = null;
        setActive(false);
      }
    }
  };
  const canSend = joined === room && connected && !failed && !active && !waiting.length;
  const statusMessage = connections.includes("outdated") ? "Restart outdated agents to use rooms."
    : !connected ? "Both agents must be connected to send a message."
    : joined !== room ? "Connecting agents…"
    : notice || (waiting.length ? "Waiting for " + waiting.join(" and ") + "…" : "");
  const portrait = (index: number, size: number, spot: "member" | "composer" | "history" = "member") => {
    const member = room.members[index];
    const composer = spot === "composer";
    const look = agents.find((agent) => agent.name === member.gem);
    return <Avatar gem={member.gem} where={member.device || member.location}
      folder={member.device ? undefined : member.location} avatar={look?.avatar} displayName={member.name}
      caste={look?.caste} color={look?.color} size={size} season="auto"
      {...(spot === "history" ? { live: true } : motion[index])} follow={composer}
      animationPriority={composer ? "active" : "still"} />;
  };
  const memberPicker = <div role="group" aria-label="Session for controls" className="grid min-w-0 gap-1">
    {room.members.map((member, i) => <button type="button" key={member.id}
      className="hover:bg-muted aria-pressed:bg-accent flex min-w-0 items-center gap-2 rounded-lg p-1 text-left disabled:opacity-50"
      aria-label={"Controls for " + member.name} aria-pressed={i === selected} disabled={!peers[i].session}
      title={member.location} onClick={() => { setSelected(i); setStatus(""); }}>
      {portrait(i, 38)}
      <span className="min-w-0 flex-1"><strong className="block truncate text-sm">{member.name}</strong>
        <span className={cn("block truncate text-xs first-letter:uppercase",
          i === selected ? "text-accent-foreground/80" : "text-muted-foreground")}>
          {connections[i] || (!motion[i].live ? "Offline" : peers[i].snapshot.running ? "Working" : "Connected")}
        </span>
      </span>
    </button>)}
  </div>;
  return <section data-slot="session-background" className="flex min-h-0 min-w-0 flex-1 dark:bg-black" aria-label="Room">
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
    <ShellHeader className="flex min-h-12 shrink-0 items-center gap-2 px-3 py-1.5">
      <SidebarTrigger className="-ml-1 shrink-0 lg:hidden" />
      <h2 className="min-w-0 flex-1 truncate font-semibold">{room.name}</h2>
      <div className="text-muted-foreground flex items-center gap-1">
        <VoiceSetupRing className="text-foreground" />
        <ItemActionsMenu {...roomCommands(room, setEditor)}>
          <Button variant="ghost" size="icon-sm" className="rounded-full pointer-coarse:size-11"
            aria-label="Room Actions" title="Room actions">
            <MoreFilled />
          </Button>
        </ItemActionsMenu>
        <Button variant="ghost" size="icon-sm" className="rounded-full pointer-coarse:size-11"
          aria-label="Close Room View" title="Close room view" onClick={onClose}>
          <CloseCircleFilled />
        </Button>
      </div>
      {target && <div className="lg:hidden"><SessionButton onClick={() => setSheet(true)} /></div>}
    </ShellHeader>
    {!target && peers[1 - selected].session && <div className="mx-auto w-full max-w-xs p-2">{memberPicker}</div>}
    {target && renderViews(target, shown, setView)}
    <div className={shown === "chat" ? "aui-root @container flex min-h-0 flex-1 flex-col" : "hidden"}>
    <div ref={scroll} className="min-h-0 flex-1 overflow-y-auto" onScroll={({ currentTarget: el }) => {
      follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 72;
    }}>
      <div className="mx-auto flex w-full max-w-[44rem] flex-col gap-6 px-4 py-6" role="log">
        {peers.some((peer) => peer.snapshot.hasEarlier) &&
          <Button variant="ghost" disabled={peers.some(({ snapshot }) => snapshot.olderStatus === "loading")}
            onClick={() => {
              follow.current = false;
              void Promise.allSettled(peers.map((peer) => peer.store.loadOlder()));
            }}>
            {peers.some(({ snapshot }) => snapshot.olderStatus === "failed") ? "Retry Earlier Messages" : "Earlier Messages"}
          </Button>}
        {!messages.length && <div className="mt-[12vh] grid justify-items-center gap-3 text-center">
          <div className="mb-5 flex -space-x-3">{portrait(0, 118)}{portrait(1, 118)}</div>
          <h3 className="max-w-full text-xl font-semibold break-words">{room.name}</h3>
          <p className="text-muted-foreground max-w-xs text-sm">Both agents see your message. Each decides when to join in.</p>
        </div>}
        {messages.map((line) => {
          const { author } = line;
          const human = author === null;
          return <article key={line.key} className={cn("min-w-0", human && "bg-muted max-w-[90%] self-end rounded-2xl px-4 py-2.5")}>
            {!human && <header className="mb-1 flex items-center gap-2 text-sm font-medium">
              {portrait(author, 38, "history")}{room.members[author].name}
              {line.input.includes("-reply-") &&
                <span className="text-muted-foreground text-xs font-normal">to {room.members[1 - author].name}</span>}
            </header>}
            {line.images?.map(({ sessionId, url }, i) =>
              <RecoveredChatPart key={i} part={{ type: "image", url }} sessionId={sessionId} />)}
            {!human ? <FileLinksContext.Provider value={fileLinks[author]}><RoomAnswerText text={line.text} /></FileLinksContext.Provider>
              : <div className="text-sm leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere]">{line.text}</div>}
            {human && <span className="text-muted-foreground mt-1 block text-xs">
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
    <div className="mx-auto w-full max-w-[44rem] shrink-0 px-4 pb-4">
      {joinError && <div role="alert" className="mb-2 text-sm">{joinError}
        <Button size="sm" variant="ghost" onClick={() => setAttempt((n) => n + 1)}>Retry connection</Button>
      </div>}
      {failed && <div role="alert" className="mb-2 text-sm">
        {failed.id.includes("-reply-") ? "Follow-up" : "Delivery"} unconfirmed for {failed.targets.map((i) => room.members[i].name).join(", ")}. {failed.hint}
        <Button size="sm" variant="ghost" disabled={!connected || joined !== room || (!!failed.attachments && !supportsImages)}
          onClick={() => void send(failed.id, failed.text, failed.targets, failed.attachments)}>Retry</Button>
        <Button size="sm" variant="ghost" onClick={() => { disarm(); setFailed(null); }}>Dismiss</Button>
      </div>}
      {!active && !failed && !joinError && statusMessage && (
        <div role="status" className="text-muted-foreground mb-2 px-2 text-xs">{statusMessage}</div>
      )}
      <RoomComposer ready={canSend} images={supportsImages}
        onStop={active ? () => exchange.current?.abort() : undefined}
        onSend={(message, attachments) => void send(roomInput(room), message, [0, 1], attachments)}
        leading={messages.length > 0 && <div className="flex shrink-0 items-end -space-x-4 @max-sm:hidden">
          {room.members.map((member, i) => <button type="button" key={member.id} data-slot="kollab_composer-gem"
            data-activity={motion[i].activity ?? undefined}
            aria-label={"Open " + member.name + " chat"} onClick={() => onSelect(member.id)}
            className="relative flex size-14 items-end justify-center hover:z-10 @lg:size-20 @xl:size-24">
            <span className="origin-bottom scale-[0.58] @lg:scale-[0.83] @xl:scale-100">{portrait(i, 96, "composer")}</span>
          </button>)}
        </div>} />
    </div>
    </div>
    </div>
    {target && <>
      <SessionPanel key={target.session_id} api={api} session={target} pool={agents} profiles={profiles}
        room={{ picker: memberPicker, openChat: () => onSelect(target.session_id) }}
        view={shown} onViewChange={setView} refreshSignal={refreshSignal}
        sheetOpen={sheet} onSheetOpenChange={setSheet} status={status} onStatus={setStatus}
        onOpenSettings={() => onOpenSettings(target)}
        onManageProviders={onManageProviders}
        onSessionUpdated={(session) => {
          if (!matchesMember(session, room.members[selected])) return;
          peers[selected].setAttached(session);
          onSessionUpdated({ ...session, instance: session.instance ?? target.instance });
        }} />
      <MobileDrawerHandles sessionOpen={sheet} onSessionOpenChange={setSheet} />
    </>}
    {editor && <RoomEditor {...editor} onUpdate={onUpdate} onForget={onForget} onClose={() => setEditor(undefined)} />}
  </section>;
}
