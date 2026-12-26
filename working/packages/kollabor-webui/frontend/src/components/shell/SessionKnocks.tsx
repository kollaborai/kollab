import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  ArrowLeft2Filled,
  ArrowRight2Filled,
  CloseCircleFilled,
  CopyFilled,
  CopySuccessFilled,
  Profile2userFilled,
  ForbiddenFilled,
} from "@aliimam/icons";

import type { EngineApi } from "@/api";
import { ClampText } from "@/components/shell/ClampText";
import { KnockFilled } from "@/components/shell/KnockIcon";
import { MENU_COLORS, MenuHoverCard, type MenuCard } from "@/components/shell/MenuHoverCard";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import {
  callCovers,
  KNOCKS_OPEN_EVENT,
  type KnocksCardData,
  RECENT_CUT_CHARS,
  type RecentMessage,
  recentOutcome,
  takeKnocksOpen,
} from "@/knocks-card";
import { cn } from "@/lib/utils";

/**
 * Knocks in an agent's session panel (#3075): a row under Context and a card below the panel, the way Context
 * opens. The card reads and acts through the connect-knocks panel, so it does exactly what Settings > Network >
 * Knocks and /connect do. Agent Decides has no backend yet (#3072), so the card does not offer it.
 */

const card = (title: string, description: string): MenuCard => ({ title, description, icon: KnockFilled, color: MENU_COLORS.session });

export const KNOCK_CARDS = {
  knocks: card("Knocks", "Who is knocking on this folder's device and who may reach your agents. Copy your knock address, knock someone, or answer a knock here."),
  copy: card("Copy Knock Address", "Copies this device's knock address. Send it to someone so they can knock. The address belongs to this folder's device, so every agent here shares it."),
  knock: card("Knock", "Paste someone's knock address and knock. Their screen rings for 5 minutes, and it redials for up to an hour if nobody answers."),
  expect: card("Expect A Knock", "Waiting on someone new? Paste their address. Their first knock is accepted without ringing you."),
  accept: card("Accept", "Adds this device to your Knock List. It does not join your network. Next you choose which of your agents it may message; nothing is allowed until you do."),
  decline: card("Decline", "Turns the knock away. Knocks from this device stay muted for an hour."),
  block: card("Block", "Refuses this device's knocks from now on. Unblock it under Blocked on this card."),
  knockBack: card("Knock Back", "Knocks on this device. Its screen rings for 5 minutes."),
  contact: card("Accepted Contact", "Open Knocks to choose which of your agents this contact may message."),
  mayMessage: card("May Message", "Which of your agents this device can message. Allow one at a time; their own tool permissions still apply."),
} as const;

export type KnocksView =
  | { name: "list" }
  | { name: "ring"; id: string; step: 1 | 2; device?: string }
  | { name: "contact"; key: string }
  | { name: "expect" };

type Act = (action: string, payload: Record<string, unknown>) => void;

const ROW = "session-panel-row h-7 w-full justify-start gap-2 px-2 text-xs font-normal pointer-coarse:min-h-11";
const clock = (seconds: number) => `${Math.floor(Math.max(0, seconds) / 60)}:${String(Math.max(0, seconds) % 60).padStart(2, "0")}`;

/** A status dot that sits on the first line of the text beside it, however that text wraps. */
function Dot({ tone, ping = false, lineHeight = 16 }: { tone: "live" | "idle"; ping?: boolean; lineHeight?: number }) {
  const color = tone === "live" ? "bg-highlight" : "bg-muted-foreground/50";
  return (
    <span aria-hidden="true" data-slot="knock-dot" className="flex shrink-0 items-center self-start" style={{ height: lineHeight }}>
      <span className="relative flex size-2">
        {ping ? <span className={cn(color, "absolute inline-flex size-full rounded-full opacity-75 motion-safe:animate-ping")} /> : null}
        <span className={cn(color, "relative inline-flex size-2 rounded-full")} />
      </span>
    </span>
  );
}

const Label = ({ children }: { children: ReactNode }) => <div className="text-muted-foreground text-[11px] font-medium">{children}</div>;
const Note = ({ children }: { children: ReactNode }) => <p className="text-muted-foreground m-0 text-[11px] leading-relaxed">{children}</p>;

function Back({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <Button type="button" variant="ghost" size="xs" className="text-muted-foreground -ml-1 self-start pointer-coarse:min-h-11" onClick={onClick}>
      <ArrowLeft2Filled className="size-3" />
      {children}
    </Button>
  );
}

/** A knock this device placed: what it is doing now, and the button that ends it. */
function CallRow({ call, name, busy, onAct }: { call: KnocksCardData["calls"][number]; name?: string; busy: string; onAct: Act }) {
  const ringing = call.state === "ringing";
  return (
    <div className="flex flex-col gap-1.5 text-xs">
      <div className="flex gap-2">
        <Dot tone={ringing ? "live" : "idle"} ping={ringing} />
        <div className="min-w-0 flex-1">
          {name ? <div className="truncate font-medium">{name}</div> : null}
          <div className={cn("tabular-nums", name && "text-muted-foreground text-[11px]")}>
            {ringing ? `Ringing, ${clock(call.left)} left` : `No answer yet. Redialing in ${clock(call.left)}`}
          </div>
        </div>
      </div>
      <Button type="button" variant="outline" size="xs" className="w-full pointer-coarse:min-h-11" disabled={Boolean(busy)} onClick={() => onAct("stop", { id: `call:${call.route}` })}>
        {ringing ? "Stop Knocking" : "Stop Redialing"}
      </Button>
    </div>
  );
}

function AgentRows({ contact, busy, onAct }: { contact: KnocksCardData["contacts"][number]; busy: string; onAct: Act }) {
  if (!contact.agents.length) return <Note>No agents are running here yet. Start one, then allow it.</Note>;
  return (
    <div className="flex flex-col gap-1">
      {contact.agents.map((agent) => (
        <label key={agent.name} className="flex cursor-pointer items-center gap-2 text-xs pointer-coarse:min-h-11">
          <span className={cn("min-w-0 flex-1 truncate", !agent.allowed && "text-muted-foreground")}>
            {agent.name}
            {agent.online ? null : <span className="text-muted-foreground"> · offline</span>}
          </span>
          <Switch
            size="sm"
            checked={agent.allowed}
            aria-label={`Let ${contact.device} message ${agent.name}`}
            disabled={Boolean(busy)}
            onCheckedChange={(on) => onAct(on ? "allow" : "disallow", { id: `allow:${contact.key}:${agent.name}` })}
          />
        </label>
      ))}
    </div>
  );
}

/** The Recent list (#3074): messages from contacts and what became of each, newest first. */
function RecentRows({
  rows,
  error,
  full,
  onRead,
}: {
  rows: RecentMessage[];
  error: boolean;
  full: Record<string, string | null>;
  onRead: (id: string) => void;
}) {
  return (
    <>
      <Label>Recent</Label>
      {error ? (
        <Note>Recent messages could not be read.</Note>
      ) : rows.length ? (
        <ul className="flex flex-col gap-2">
          {rows.map((row) => {
            const when = new Date(row.at * 1000).toLocaleString(undefined, {
              month: "short",
              day: "numeric",
              hour: "numeric",
              minute: "2-digit",
            });
            const outcome = recentOutcome(row);
            // Only a row the hub cut has more text to fetch; hovering or tapping it asks once.
            const ask = [...row.text].length >= RECENT_CUT_CHARS ? () => onRead(row.id) : undefined;
            const got = full[row.id];
            return (
              <li
                key={row.id}
                aria-label={`${row.device}, ${when}, ${outcome}`}
                className="flex min-w-0 flex-col gap-1 pointer-coarse:min-h-11"
                onPointerEnter={ask}
                onFocus={ask}
                onClick={ask}
              >
                <div className="text-xs">
                  <span className="font-medium">{row.device}</span>
                  <span className="text-muted-foreground"> · {when}</span>
                </div>
                <ClampText
                  text={got === null ? "This message is no longer kept." : (got ?? row.text)}
                  title={`${row.device}'s message`}
                />
                <div className="text-muted-foreground text-[11px]">{outcome}</div>
              </li>
            );
          })}
        </ul>
      ) : (
        <Note>No messages from contacts yet.</Note>
      )}
    </>
  );
}

// Who sees a contact's messages first (#3071): each choice, with the one line under it.
const TRUST_CHOICES = [
  { level: "open", label: "Always Allow", line: "Straight to any of your agents. Nobody is asked." },
  { level: "agents", label: "Allow Some Agents", line: "Only the agents you allow below." },
  { level: "ask", label: "Ask Me", line: "New messages wait for you first." },
] as const;

/** Messages that wait for the owner (#3071): each with its device, agent, time left, and Accept or Decline. */
function HeldRows({ rows, waiting, busy, full, onAct }: { rows: { device: string; id: string; agent: string; text: string; at: number; left: number }[]; waiting: number; busy: string; full: Record<string, string | null>; onAct: Act }) {
  if (!rows.length && !waiting) return null;
  return (
    <div className="flex flex-col gap-2">
      {rows.map((row) => {
        // Accept sends all of it to the agent, so all of it has to be here first.
        const reading = [...row.text].length >= RECENT_CUT_CHARS && typeof full[row.id] !== "string";
        return (
          <div key={row.id} className="flex gap-2">
            <Dot tone="live" />
            <div className="min-w-0 flex-1">
              <div className="text-xs">
                <span className="font-medium">{row.device}</span>
                <span className="text-muted-foreground"> · {row.agent} · {clock(row.left)} left</span>
              </div>
              <ClampText text={full[row.id] ?? row.text} title={`${row.device}'s message`} />
              <div className="mt-1 flex gap-1">
                <Button type="button" size="xs" className="pointer-coarse:min-h-11 pointer-coarse:px-3" disabled={Boolean(busy) || reading} onClick={() => onAct("accept_message", { id: row.id })}>
                  Accept
                </Button>
                <Button type="button" variant="outline" size="xs" className="pointer-coarse:min-h-11 pointer-coarse:px-3" disabled={Boolean(busy)} onClick={() => onAct("decline_message", { id: row.id })}>
                  Decline
                </Button>
              </div>
              {reading ? <Note>Loading the whole message…</Note> : null}
            </div>
          </div>
        );
      })}
      {waiting > rows.length ? <Note>{waiting - rows.length} more waiting</Note> : null}
    </div>
  );
}

/** The three choices as one radio group (#3071). The saved choice is checked; a change saves at once. */
function TrustChoices({ contact, busy, onAct }: { contact: KnocksCardData["contacts"][number]; busy: string; onAct: Act }) {
  const trust = contact.trust ?? "agents";
  return (
    <div role="radiogroup" aria-label="Who Sees Their Messages First" className="flex flex-col gap-1.5">
      {TRUST_CHOICES.map((choice) => (
        <label key={choice.level} className="flex cursor-pointer items-start gap-2 text-xs pointer-coarse:min-h-11">
          <input
            type="radio"
            name={`trust-${contact.key}`}
            value={choice.level}
            checked={trust === choice.level}
            disabled={Boolean(busy)}
            onChange={() => onAct("trust", { key: contact.key, level: choice.level })}
            className="mt-0.5 accent-highlight dark:[color-scheme:dark]"
          />
          <span className="min-w-0 flex-1">
            <span className="block font-medium">{choice.label}</span>
            <span className="text-muted-foreground block text-[11px]">{choice.line}</span>
          </span>
        </label>
      ))}
    </div>
  );
}

/** The card's views, drawn from data alone so each can be checked without an engine. */
export function KnocksCardBody({
  data,
  view,
  busy,
  message,
  messageError = false,
  surface,
  copied,
  onView,
  onAct,
  onClose,
  onCopy,
  full = {},
  onRead = () => {},
}: {
  data: KnocksCardData | null;
  view: KnocksView;
  busy: string;
  message: string;
  messageError?: boolean;
  surface: "panel" | "sheet" | "peek";
  copied: boolean;
  onView: (view: KnocksView) => void;
  onAct: Act;
  onClose: () => void;
  onCopy: () => void;
  /** Full texts already read for Recent rows, by row id; null when the message is gone. */
  full?: Record<string, string | null>;
  onRead?: (id: string) => void;
}) {
  const [address, setAddress] = useState("");
  const [expectRoute, setExpectRoute] = useState("");
  // The missed knock whose Delete was pressed once: it cannot be undone, so it asks first.
  const [deleting, setDeleting] = useState("");
  const head = (right: ReactNode = null) => (
    <div className="flex items-center justify-between gap-2">
      <h3 className="text-xs font-semibold">Knocks</h3>
      <span className="text-muted-foreground ml-auto text-[11px] tabular-nums">{right}</span>
      <Button type="button" variant="ghost" size="icon-xs" aria-label="Close knocks" title="Close" className="text-muted-foreground -mr-1 pointer-coarse:size-11" onClick={onClose}>
        <CloseCircleFilled className="size-3.5" />
      </Button>
    </div>
  );
  const status = message ? <p role={messageError ? "alert" : "status"} className={`${messageError ? "text-destructive" : "text-muted-foreground"} m-0 text-[11px] leading-relaxed break-words`}>{message}</p> : null;
  let body: ReactNode;

  if (!data) {
    body = (
      <>
        {head()}
        <Note>Knocks are unavailable right now. Trying again every few seconds.</Note>
      </>
    );
  } else if (view.name === "ring") {
    const entry = data.ringing.find((row) => row.id === view.id);
    const device = view.device ?? entry?.device ?? "";
    if (view.step === 1 && !entry) {
      body = (
        <>
          <Back onClick={() => onView({ name: "list" })}>Knocks</Back>
          <Note>That knock is no longer ringing.</Note>
          {status}
        </>
      );
    } else if (view.step === 1 && entry) {
      const letInOnce = `${entry.device} can hold one conversation with ${data.agent}. It is not added to your Knock List, and it is gone when the conversation ends or after an hour.`;
      body = (
        <>
          {head(`${clock(entry.left)} left`)}
          <div className="flex gap-2">
            <Dot tone="live" ping />
            <div className="min-w-0">
              <div className="text-xs font-semibold">{entry.device} is knocking</div>
              <ClampText text={entry.text} title={`${entry.device}'s message`} />
            </div>
          </div>
          <Label>Step 1 of 2 · Add this device?</Label>
          <div className={data.agent ? "grid grid-cols-2 gap-2" : "flex gap-2"}>
            <MenuHoverCard card={KNOCK_CARDS.accept}>
              <Button type="button" size="xs" className="flex-1 pointer-coarse:min-h-11" disabled={Boolean(busy)} onClick={() => onAct("accept", { id: `ringing:${entry.id}` })}>
                Accept
              </Button>
            </MenuHoverCard>
            {data.agent ? (
              <MenuHoverCard card={card("Let In Once", letInOnce)}>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  className="pointer-coarse:min-h-11 pointer-coarse:px-3"
                  disabled={Boolean(busy)}
                  onClick={() => onAct("accept_once", { id: `ringing:${entry.id}`, agent: data.agent })}
                >
                  Let In Once
                </Button>
              </MenuHoverCard>
            ) : null}
            <MenuHoverCard card={KNOCK_CARDS.decline}>
              <Button type="button" variant="outline" size="xs" className="pointer-coarse:min-h-11 pointer-coarse:px-3" disabled={Boolean(busy)} onClick={() => onAct("reject", { id: `ringing:${entry.id}` })}>
                Decline
              </Button>
            </MenuHoverCard>
            <MenuHoverCard card={KNOCK_CARDS.block}>
              <Button type="button" variant="outline" size="xs" className="pointer-coarse:min-h-11 pointer-coarse:px-3" disabled={Boolean(busy)} onClick={() => onAct("block", { id: `ringing:${entry.id}` })}>
                Block
              </Button>
            </MenuHoverCard>
          </div>
          {status}
          <Note>Accept adds {entry.device} to your Knock List. Next, you choose which agents it may message. {data.agent ? `Let In Once lets it hold one conversation with ${data.agent}, up to one hour, without adding it. ` : ""}Decline turns it away and mutes its knocks for an hour. Block refuses this device from now on.</Note>
        </>
      );
    } else {
      const contact = data.contacts.find((row) => row.device === device);
      body = (
        <>
          {head()}
          <div className="flex gap-2">
            <Dot tone="live" />
            <div className="min-w-0 text-xs font-semibold">{device} is on your Knock List</div>
          </div>
          <Label>Step 2 of 2 · Which of your agents may {device} message?</Label>
          {contact ? <AgentRows contact={contact} busy={busy} onAct={onAct} /> : <Note>Waiting for {device} to show up…</Note>}
          {status}
          <Note>Nothing is allowed until you choose. Their own tool permissions still apply, and you can change this later from the Knock List.</Note>
          <Button type="button" size="xs" className="w-full pointer-coarse:min-h-11" onClick={() => onView({ name: "list" })}>
            Done
          </Button>
        </>
      );
    }
  } else if (view.name === "contact") {
    const contact = data.contacts.find((row) => row.key === view.key);
    const call = data.calls.find((row) => row.route === contact?.route);
    body = contact ? (
      <>
        <Back onClick={() => onView({ name: "list" })}>Knock List</Back>
        <div className="text-xs font-semibold">{contact.device}</div>
        <HeldRows
          rows={(contact.held ?? []).map((row) => ({ device: contact.device, ...row }))}
          waiting={contact.waiting ?? 0}
          busy={busy}
          full={full}
          onAct={onAct}
        />
        <Label>Who Sees Their Messages First</Label>
        <TrustChoices contact={contact} busy={busy} onAct={onAct} />
        {contact.trust === "open" && data.network_manual ? (
          <Note>Network trust is set to manual, which overrides Always Allow: {contact.device} can message only the agents you allow.</Note>
        ) : null}
        {contact.trust === "open" && !data.network_manual ? null : (
          <>
            <MenuHoverCard card={KNOCK_CARDS.mayMessage}>
              <div className="w-fit">
                <Label>May Message</Label>
              </div>
            </MenuHoverCard>
            <AgentRows contact={contact} busy={busy} onAct={onAct} />
          </>
        )}
        {status}
        {call ? (
          <CallRow call={call} busy={busy} onAct={onAct} />
        ) : (
          <MenuHoverCard card={KNOCK_CARDS.knockBack}>
            <Button type="button" variant="secondary" size="xs" className="w-full pointer-coarse:min-h-11" disabled={Boolean(busy)} onClick={() => onAct("knock", { address: `${data.domain}/c/${contact.route}` })}>
              <KnockFilled className="size-3.5" />
              Knock Back
            </Button>
          </MenuHoverCard>
        )}
        <div className="flex flex-col gap-1">
          <MenuHoverCard card={KNOCK_CARDS.block}>
            <Button type="button" variant="outline" size="xs" className="self-start pointer-coarse:px-3 pointer-coarse:min-h-11" disabled={Boolean(busy)} onClick={() => onAct("block_route", { block_route: contact.route })}>
              <ForbiddenFilled className="size-3.5" />
              Block Knocks
            </Button>
          </MenuHoverCard>
          <Note>Blocking stops its knocks only. {contact.trust === "open" && !data.network_manual ? "It can still message any of your agents." : "The agents you allow above can still be messaged."} Unblock it under Blocked in Knocks.</Note>
        </div>
        <RecentRows
          rows={(data.recent ?? []).filter((row) => row.device === contact.device)}
          error={Boolean(data.recent_error)}
          full={full}
          onRead={onRead}
        />
      </>
    ) : (
      <>
        <Back onClick={() => onView({ name: "list" })}>Knock List</Back>
        <Note>That device is no longer on your Knock List.</Note>
      </>
    );
  } else if (view.name === "expect") {
    const submit = (event: FormEvent) => {
      event.preventDefault();
      if (expectRoute.trim()) onAct("expect", { expect_route: expectRoute.trim() });
      setExpectRoute("");
    };
    body = (
      <>
        <Back onClick={() => onView({ name: "list" })}>Knocks</Back>
        <h3 className="text-xs font-semibold">Expect A Knock</h3>
        <Note>Waiting on someone new? Paste their address. Their first knock is accepted without ringing you.</Note>
        <form className="flex gap-2" onSubmit={submit}>
          <Input value={expectRoute} onChange={(event) => setExpectRoute(event.target.value)} placeholder="Paste an address" aria-label="Address to expect" className="h-7 min-w-0 flex-1 px-2 text-xs pointer-coarse:min-h-11" />
          <Button type="submit" variant="secondary" size="xs" className="h-7 pointer-coarse:min-h-11" disabled={Boolean(busy) || !expectRoute.trim()}>
            Expect
          </Button>
        </form>
        {data.expected.length ? (
          <>
            <Label>Expecting</Label>
            <div className="flex flex-col gap-1">
              {data.expected.map((route) => (
                <div key={route} className="flex items-center gap-2 text-xs">
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px]">{route}</span>
                  <Button type="button" variant="ghost" size="xs" className="pointer-coarse:min-h-11" disabled={Boolean(busy)} onClick={() => onAct("unexpect", { id: `contact:${route}` })}>
                    Remove
                  </Button>
                </div>
              ))}
            </div>
          </>
        ) : (
          <Note>Nothing expected yet.</Note>
        )}
        {status}
      </>
    );
  } else {
    const knock = (event: FormEvent) => {
      event.preventDefault();
      if (address.trim()) onAct("knock", { address: address.trim() });
      setAddress("");
    };
    body = (
      <>
        {head(data.online ? null : "Offline")}
        {status}
        {data.online ? null : <Note>This device is offline: knocks cannot reach it.</Note>}
        <HeldRows
          rows={data.contacts.flatMap((item) => (item.held ?? []).map((row) => ({ device: item.device, ...row }))).sort((a, b) => b.at - a.at)}
          waiting={data.contacts.reduce((sum, item) => sum + (item.waiting ?? 0), 0)}
          busy={busy}
          full={full}
          onAct={onAct}
        />
        <MenuHoverCard card={KNOCK_CARDS.copy}>
          <Button type="button" variant="secondary" size="xs" className="h-7 w-full pointer-coarse:min-h-11" disabled={!data.address} onClick={onCopy}>
            {copied ? <CopySuccessFilled className="size-3.5" /> : <CopyFilled className="size-3.5" />}
            {copied ? "Copied" : "Copy Knock Address"}
          </Button>
        </MenuHoverCard>
        <form className="flex gap-2" onSubmit={knock}>
          <Input value={address} onChange={(event) => setAddress(event.target.value)} placeholder="Paste an address" aria-label="Knock address" className="h-7 min-w-0 flex-1 px-2 text-xs pointer-coarse:min-h-11" />
          <MenuHoverCard card={KNOCK_CARDS.knock}>
            <Button type="submit" variant="secondary" size="xs" className="h-7 pointer-coarse:min-h-11" disabled={Boolean(busy) || !address.trim()}>
              <KnockFilled className="size-3.5" />
              Knock
            </Button>
          </MenuHoverCard>
        </form>
        {data.calls.map((call) => (
          <CallRow key={call.route} call={call} name={data.contacts.find((row) => row.route === call.route)?.device || call.target} busy={busy} onAct={onAct} />
        ))}
        {data.ringing.length ? (
          <>
            <Label>Knocking Now</Label>
            <div className="-mx-2 flex flex-col">
              {data.ringing.map((row) => (
                <Button key={row.id} type="button" variant="ghost" size="sm" className={cn(ROW, "h-auto py-1.5")} onClick={() => onView({ name: "ring", id: row.id, step: 1 })}>
                  <Dot tone="live" ping />
                  <span className="min-w-0 flex-1 text-left">
                    <span className="block truncate font-medium">{row.device}</span>
                    <span className="text-muted-foreground block text-[11px]">{clock(row.left)} left</span>
                  </span>
                  <span className="text-highlight text-[11px] font-medium">View</span>
                </Button>
              ))}
            </div>
          </>
        ) : null}
        <MenuHoverCard card={KNOCK_CARDS.expect}>
          <Button type="button" variant="ghost" size="sm" className={cn(ROW, "-mx-2 w-[calc(100%+1rem)]")} onClick={() => onView({ name: "expect" })}>
            <Profile2userFilled className="size-3.5 shrink-0" />
            <span className="shrink-0">Expect A Knock</span>
            <span className="text-muted-foreground ml-auto text-[11px] tabular-nums">{data.expected.length || ""}</span>
            <ArrowRight2Filled className="text-muted-foreground size-3 shrink-0" />
          </Button>
        </MenuHoverCard>
        <Label>Knock List</Label>
        {data.contacts.length ? (
          <div className="-mx-2 flex flex-col">
            {data.contacts.map((contact) => {
              const allowed = contact.agents.filter((agent) => agent.allowed).length;
              return (
                <Button key={contact.key} type="button" variant="ghost" size="sm" className={cn(ROW, "h-auto py-1.5")} onClick={() => onView({ name: "contact", key: contact.key })}>
                  <span className="min-w-0 flex-1 text-left">
                    <span className="block truncate font-medium">{contact.device}</span>
                    <span className="text-muted-foreground block text-[11px]">
                      {contact.trust === "open" && !data.network_manual ? "Always allowed" : contact.trust === "ask" ? "Asks you first" : allowed ? `May message ${allowed} ${allowed === 1 ? "agent" : "agents"}` : "May message no agents yet"}
                    </span>
                  </span>
                  <ArrowRight2Filled className="text-muted-foreground size-3 shrink-0" />
                </Button>
              );
            })}
          </div>
        ) : (
          <Note>Accept a knock and its device shows up here.</Note>
        )}
        {data.guests?.length ? (
          <>
            <Label>In For This Conversation</Label>
            <div className="flex flex-col gap-2">
              {data.guests.map((guest) => (
                <div key={guest.route} className="flex items-center gap-2 text-xs">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{guest.device}</span>
                    <span className="text-muted-foreground block truncate text-[11px]">
                      {guest.agent} · {Math.ceil(guest.left / 60)} min left
                    </span>
                  </span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    className="pointer-coarse:min-h-11"
                    disabled={Boolean(busy)}
                    onClick={() => onAct("end_guest", { id: `guest:${guest.route}` })}
                  >
                    End Now
                  </Button>
                </div>
              ))}
            </div>
          </>
        ) : null}
        {data.missed.length ? (
          <>
            <Label>Missed</Label>
            <div className="flex flex-col gap-2">
              {data.missed.map((row) => (
                <div key={row.id} className="flex gap-2">
                  <Dot tone="idle" />
                  <div className="min-w-0 flex-1">
                    <div className="text-xs">
                      <span className="font-medium">{row.device}</span>
                      <span className="text-muted-foreground"> · {new Date(row.at * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</span>
                    </div>
                    <ClampText text={row.text} title={`${row.device}'s message`} />
                    {deleting === row.id ? (
                      <div className="mt-1 flex flex-col gap-1.5">
                        <Note>Delete this knock? You cannot undo it.</Note>
                        <div className="flex gap-1">
                          <Button
                            type="button"
                            variant="destructive"
                            size="xs"
                            className="pointer-coarse:min-h-11 pointer-coarse:px-3"
                            disabled={Boolean(busy)}
                            onClick={() => {
                              setDeleting("");
                              onAct("delete", { id: `missed:${row.id}` });
                            }}
                          >
                            Delete Knock
                          </Button>
                          <Button type="button" variant="outline" size="xs" className="pointer-coarse:min-h-11 pointer-coarse:px-3" onClick={() => setDeleting("")}>
                            Keep
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <div className="mt-1 flex gap-1">
                        <MenuHoverCard card={KNOCK_CARDS.knockBack}>
                          <Button type="button" variant="outline" size="xs" className="pointer-coarse:min-h-11 pointer-coarse:px-3" disabled={Boolean(busy)} onClick={() => onAct("knock_back", { id: `missed:${row.id}` })}>
                            <KnockFilled className="size-3.5" />
                            Knock Back
                          </Button>
                        </MenuHoverCard>
                        <MenuHoverCard card={KNOCK_CARDS.block}>
                          <Button type="button" variant="outline" size="xs" className="pointer-coarse:min-h-11 pointer-coarse:px-3" disabled={Boolean(busy)} onClick={() => onAct("block", { id: `missed:${row.id}` })}>
                            Block
                          </Button>
                        </MenuHoverCard>
                        <Button type="button" variant="ghost" size="xs" className="pointer-coarse:min-h-11 pointer-coarse:px-3" disabled={Boolean(busy)} onClick={() => setDeleting(row.id)}>
                          Delete
                        </Button>
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </>
        ) : null}
        {data.blocked.length ? (
          <>
            <Label>Blocked</Label>
            <div className="flex flex-col gap-1">
              {data.blocked.map((row) => (
                <div key={row.route} className="flex items-center gap-2 text-xs">
                  <span className="min-w-0 flex-1 truncate">{row.device || <span className="font-mono text-[11px]">{row.route}</span>}</span>
                  <Button type="button" variant="ghost" size="xs" className="pointer-coarse:min-h-11" disabled={Boolean(busy)} onClick={() => onAct("unblock", { id: `blocked:${row.route}` })}>
                    Unblock
                  </Button>
                </div>
              ))}
            </div>
          </>
        ) : null}
        <RecentRows rows={data.recent ?? []} error={Boolean(data.recent_error)} full={full} onRead={onRead} />
      </>
    );
  }

  return (
    <section
      id="session-knocks-card"
      aria-label="Knocks"
      className={
        surface === "sheet"
          ? "bg-sidebar-accent text-sidebar-accent-foreground [&_[data-variant=secondary]]:bg-foreground/10 mt-3 flex min-w-0 flex-col gap-2 rounded-xl p-3"
          : surface === "peek"
            ? "mt-3 flex min-w-0 flex-col gap-2"
            : "bg-sidebar text-sidebar-foreground flex min-w-0 flex-col gap-2 rounded-xl p-3 shadow-lg"
      }
    >
      {body}
    </section>
  );
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.cssText = "position:fixed;opacity:0";
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
}

/** The Knocks row and its card. `counts` is the folder's network summary; with none, the row is left out. */
export function SessionKnocks({
  api,
  sessionId,
  counts,
  cardHost,
  cardSurface = "panel",
}: {
  api: EngineApi;
  sessionId: string;
  counts: { ringing: number; missed: number; waiting?: number };
  cardHost?: HTMLElement | null;
  cardSurface?: "panel" | "sheet" | "peek";
}) {
  const [expanded, setExpanded] = useState(false);
  const [view, setView] = useState<KnocksView>({ name: "list" });
  const [data, setData] = useState<KnocksCardData | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [messageError, setMessageError] = useState(false);
  const [copied, setCopied] = useState(false);
  // A Recent row's full text, asked for once when its cut preview is hovered or tapped (#3074).
  const [full, setFull] = useState<Record<string, string | null>>({});
  const asked = useRef(new Set<string>());
  // An open from the knock notice lands on the first ringing knock once the card has its data.
  const wantRing = useRef(false);
  // An open from the notice also brings the card on screen: on a phone it sits below the sheet's rows.
  const reveal = useRef(false);
  const generation = useRef(0);
  const current = useRef(sessionId);
  current.current = sessionId;

  useEffect(() => {
    setExpanded(false);
    setView({ name: "list" });
    setData(null);
    setLoaded(false);
    setMessage("");
    setFull({});
    asked.current = new Set();
    // The folded rail's peek is only a hover preview: the panel opens in full for a notice's View instead.
    if (cardSurface === "peek") return;
    const open = () => {
      wantRing.current = true;
      reveal.current = true;
      setMessage("");
      setView({ name: "list" });
      setExpanded(true);
    };
    if (takeKnocksOpen(sessionId)) open();
    const onOpen = (event: Event) => {
      if ((event as CustomEvent<string>).detail !== sessionId) return;
      takeKnocksOpen(sessionId);
      open();
    };
    window.addEventListener(KNOCKS_OPEN_EVENT, onOpen);
    return () => window.removeEventListener(KNOCKS_OPEN_EVENT, onOpen);
  }, [sessionId, cardSurface]);

  const take = useCallback((fresh: KnocksCardData | null) => {
    setData(fresh);
    setLoaded(true);
    if (wantRing.current && fresh) {
      wantRing.current = false;
      if (fresh.ringing[0]) setView({ name: "ring", id: fresh.ringing[0].id, step: 1 });
    }
  }, []);

  const load = useCallback(async () => {
    const mine = ++generation.current;
    const requested = sessionId;
    try {
      const panel = (await api.getPanel(requested, "connect-knocks")) as { knocks?: KnocksCardData };
      if (mine === generation.current && current.current === requested) take(panel.knocks ?? null);
    } catch {
      if (mine === generation.current && current.current === requested) take(null);
    }
  }, [api, sessionId, take]);

  // A human is looking while the card is open, so it refreshes like the knock screen does; closed, it reads nothing.
  useEffect(() => {
    if (!expanded) return;
    // Only while the tab can be seen: a hidden tab (or a phone in a pocket over PhoneLink) reads nothing, and catches
    // up once when it shows again.
    const seen = () => document.visibilityState !== "hidden";
    if (seen()) void load();
    const timer = window.setInterval(() => {
      if (seen()) void load();
    }, 2000);
    const onVisibility = () => {
      if (seen()) void load();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [expanded, load]);

  const act: Act = (action, payload) => {
    const requested = sessionId;
    const ringDevice = view.name === "ring" ? data?.ringing.find((row) => row.id === view.id)?.device : undefined;
    setBusy(action);
    setMessageError(false);
    setMessage("");
    generation.current++; // a poll already in flight must not overwrite what this action returns
    void api
      .panelAction(requested, "connect-knocks", action, payload)
      .then((result) => {
        if (current.current !== requested) return;
        generation.current++; // nor may one that started while this action was under way
        const fresh = (result.panel as { knocks?: KnocksCardData } | null | undefined)?.knocks;
        if (fresh) take(fresh);
        if (!result.ok) {
          setMessageError(true);
          setMessage(result.message || Object.values(result.errors ?? {})[0] || "That did not work. Try again.");
          return;
        }
        // A contact that knocked again keeps its trust and agents, so step 2's "nothing is allowed" would be false.
        const known = action === "accept" ? fresh?.contacts.find((row) => row.device === ringDevice) : undefined;
        if (known && ((known.trust ?? "agents") !== "agents" || known.agents.some((agent) => agent.allowed))) {
          setView({ name: "contact", key: known.key });
          return;
        }
        if (action === "accept" && view.name === "ring") {
          setView({ name: "ring", id: view.id, step: 2, device: ringDevice });
          return;
        }
        // Let In Once (#3073) has its one agent already, so step 2 has nothing to choose.
        if ((action === "reject" || action === "block" || action === "accept_once") && view.name === "ring")
          setView({ name: "list" });
        if (action === "block_route" && view.name === "contact") setView({ name: "list" });
        // The row already named who; the address never belongs on screen.
        const line = action === "stop" ? "Stopped knocking." : action === "block_route" ? "Knocks blocked." : result.message ?? "";
        setMessage(callCovers(fresh, line) ? "" : line);
      })
      .catch((error: unknown) => {
        if (current.current === requested) {
          setMessageError(true);
          setMessage(error instanceof Error ? error.message : "That did not work. Try again.");
        }
      })
      .finally(() => {
        if (current.current === requested) setBusy("");
      });
  };

  useEffect(() => {
    if (!expanded || !loaded || !reveal.current) return;
    reveal.current = false;
    document.getElementById("session-knocks-card")?.scrollIntoView({ block: "nearest" });
  }, [expanded, loaded, view]);

  // Not an act: a read leaves the busy state and the status line alone.
  const read = (id: string) => {
    if (asked.current.has(id)) return;
    asked.current.add(id);
    const requested = sessionId;
    void api
      .panelAction(requested, "connect-knocks", "message", { id })
      .then((result) => {
        if (current.current !== requested) return;
        const text = result.ok && typeof result.message === "string" ? result.message : null;
        if (text === null) asked.current.delete(id);
        setFull((prev) => (prev[id] === text ? prev : { ...prev, [id]: text }));
      })
      .catch(() => {
        // A failed read is not a message that is gone: the preview stays, and the next look asks again.
        asked.current.delete(id);
      });
  };

  // A held message goes to an agent on Accept, so all of it is here before the owner answers (#3071).
  useEffect(() => {
    if (!expanded) return;
    for (const item of data?.contacts ?? [])
      for (const row of item.held ?? []) if ([...row.text].length >= RECENT_CUT_CHARS) read(row.id);
  });

  const copy = () => {
    if (!data?.address) return;
    void copyText(data.address).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    });
  };

  const cardNode =
    expanded && loaded ? (
      <KnocksCardBody
        data={data}
        view={view}
        busy={busy}
        message={message}
        messageError={messageError}
        surface={cardSurface}
        copied={copied}
        onView={(next) => {
          setMessage("");
          setView(next);
        }}
        onAct={act}
        onClose={() => setExpanded(false)}
        onCopy={copy}
        full={full}
        onRead={read}
      />
    ) : null;

  // Only the row sits inside its hover card: React counts a portaled card as inside whatever wraps it, so a
  // wrapped card would open the row's hover card over its own (the cut text's full-text card among them).
  return (
    <>
      <MenuHoverCard card={KNOCK_CARDS.knocks}>
        <div className="w-full">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={expanded}
            aria-controls="session-knocks-card"
            className={cn(ROW, expanded && "bg-accent text-accent-foreground")}
            onClick={() => {
              setMessage("");
              setView({ name: "list" });
              setExpanded((open) => !open);
            }}
          >
            <KnockFilled className="size-3.5 shrink-0" />
            <span className="shrink-0">Knocks</span>
            <span className="ml-auto text-[11px] tabular-nums">
              {counts.ringing ? (
                <span className="text-highlight font-medium">{counts.ringing} ringing</span>
              ) : counts.waiting ? (
                <span className="text-highlight font-medium">{counts.waiting} waiting</span>
              ) : counts.missed ? (
                <span className="text-muted-foreground">{counts.missed} missed</span>
              ) : null}
            </span>
          </Button>
        </div>
      </MenuHoverCard>
      {cardHost ? (cardNode ? createPortal(cardNode, cardHost) : null) : cardNode}
    </>
  );
}
