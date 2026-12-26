import { cloneElement, useId, useLayoutEffect, useRef, useState, type ComponentProps, type ReactElement, type ReactNode } from "react";
import { ArrowDownFilled, StarFilled } from "@aliimam/icons";
import { MascotAvatar } from "@/components/agents/Avatar";
import { ProviderMark } from "@/components/icons/ProviderMark";
import { Button } from "@/components/ui/button";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import type { PinLayout } from "./pin-rows";
import { Switch } from "@/components/ui/switch";
import { SidebarMenuButton } from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";
import { sidebarTypeName } from "./sidebar-agent-type";
import { AgentSidebarRow } from "./AgentSidebarRow";
import { dockDefaults, type DockOptions, type useDockSettings } from "./agent-dock";
import type { useMascotHop } from "./mascot-hop";
import type { RoomMember } from "./agent-rooms";

export type DockAgent = {
  key: string;
  name: string;
  location: string;
  avatar: ReactElement<ComponentProps<typeof MascotAvatar>>;
  type?: string;
  role?: string;
  description?: string;
  model?: string;
  provider?: string;
  activity: string;
  waiting?: boolean;
  unread?: boolean;
  active?: boolean;
  disabled?: boolean;
  opening?: boolean;
  error?: string;
  title?: string;
  testId?: string;
  member?: RoomMember;
  open: () => Promise<boolean>;
  hide: () => void | Promise<void>;
  properties?: (tab?: "chat") => void;
  remove?: () => void;
};

/** Measure only when pins change. Moves are relative to the shelf, even when scrolled. */
export function usePinShelf(pins: DockAgent[], layout: PinLayout, motion: boolean, expanded: boolean) {
  const ref = useRef<HTMLElement>(null);
  const reveal = useRef<{ key: string; previewed: boolean } | null>(null);
  const positions = useRef(new Map<string, { x: number; y: number }>());
  const order = JSON.stringify([layout, pins.map((pin) => pin.key)]);
  useLayoutEffect(() => {
    const previous = positions.current;
    const next = new Map<string, { x: number; y: number }>();
    positions.current = next;
    const shelf = ref.current;
    if (!shelf || !expanded) return;
    const animate = motion && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const target = reveal.current;
    reveal.current = null;
    if (!animate && !target) return;
    for (const tile of shelf.querySelectorAll<HTMLElement>("[data-pin=true]")) {
      const key = tile.dataset.dockKey!;
      const slot = tile.parentElement!;
      const x = slot.offsetLeft, y = slot.offsetTop;
      // Scroll only this shelf, and only after the user's pin or reorder gesture.
      // A presence update must not take the user away from the pins they are viewing.
      if (key === target?.key) {
        const padding = getComputedStyle(shelf);
        const top = y - parseFloat(padding.scrollPaddingTop);
        const bottom = y + slot.offsetHeight + parseFloat(padding.paddingBottom) - shelf.clientHeight;
        if (top < shelf.scrollTop || bottom > shelf.scrollTop) {
          shelf.scrollTo({ top: top < shelf.scrollTop ? top : bottom, behavior: animate ? "smooth" : "instant" });
        }
      }
      next.set(key, { x, y });
      const was = previous.get(key);
      if (target?.previewed || !animate || !was || (was.x === x && was.y === y)) continue;
      tile.animate?.([
        { transform: `translate(${was.x - x}px, ${was.y - y}px)` },
        { transform: "translateY(-3px) scale(1.035)", offset: .8 },
        { transform: "none" },
      ], { duration: 320, easing: "cubic-bezier(.22,.8,.26,1)" });
    }
  }, [order, motion, expanded]);
  return { ref, reveal };
}

export function agentMatches(agent: DockAgent, query: string) {
  return [agent.name, agent.location, sidebarTypeName(agent.type, agent.role), agent.type, agent.provider, agent.avatar.props.gem]
    .some((value) => value?.toLowerCase().includes(query));
}

export function dockId(agent: DockAgent, pin: boolean) {
  return pin ? "pin:" + agent.key : agent.key;
}

function Details({ agent, options }: { agent: DockAgent; options: DockOptions }) {
  const role = sidebarTypeName(agent.type, agent.role);
  const showActivity = options.activity && agent.activity && agent.activity !== agent.description && agent.activity !== agent.location;
  return <div className="dock-tooltip flex max-w-60 flex-col gap-1.5 text-left">
    <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
      <strong className="flex min-w-0 items-center gap-1.5 text-sm">
        {options.providers && <ProviderMark id={agent.provider} size={16} inverse />}
        <span className="min-w-0">{agent.name}</span>
      </strong>
      {role && <span aria-hidden="true" className="dock-type font-medium opacity-75">{role}</span>}
      {agent.model?.trim() && <span className="dock-model">{agent.model.trim()}</span>}
    </div>
    {agent.description && <span className="line-clamp-3 opacity-80">{agent.description}</span>}
    {(agent.waiting || agent.unread) && <span className="flex items-center gap-1.5 font-medium">
      <DockSignal waiting={agent.waiting} unread={agent.unread} />
      {agent.waiting ? "Waiting for Approval" : "New Activity"}
    </span>}
    {showActivity && <span className="line-clamp-2 font-medium">{agent.activity}</span>}
    {agent.location && <span className="line-clamp-2 text-xs opacity-70">{agent.location}</span>}
  </div>;
}

/** Place the card beyond the other pins. Measure on entry, not while the app is idle. */
function DockButton({ agent, options, description, ...props }: ComponentProps<typeof SidebarMenuButton> & {
  agent: DockAgent; options: DockOptions; description: string;
}) {
  const id = useId();
  // Pangea supplies aria-describedby, which takes precedence over aria-description.
  // Put the type and status before the keyboard instructions, even with the card closed.
  const describedBy = [description && id, props["aria-describedby"]].filter(Boolean).join(" ");
  const [offset, setOffset] = useState(10);
  const align = ({ currentTarget }: { currentTarget: HTMLButtonElement }) => {
    const shelf = currentTarget.closest("[data-pin-shelf]");
    if (!shelf) return;
    const edge = shelf.getBoundingClientRect().right;
    const room = window.innerWidth - edge;
    setOffset(room >= 288 ? edge - currentTarget.getBoundingClientRect().right + 12 : 10);
  };
  return <>
    {description && <span hidden id={id}>{description}</span>}
    <SidebarMenuButton {...props} aria-describedby={describedBy || undefined} onPointerEnter={align} onFocus={align}
      tooltip={{ hidden: false, sideOffset: offset, collisionPadding: 10,
        className: cn("dock-tag", options.motion && "dock-pop"),
        children: <Details agent={agent} options={options} /> }} />
  </>;
}

function DockSignal({ waiting, unread }: Pick<DockAgent, "waiting" | "unread">) {
  if (!waiting && !unread) return null;
  return <span role="img" className={cn("dock-signal", waiting && "waiting")}
    aria-label={waiting ? "Waiting for Approval" : "New Activity"} />;
}

function AgentFace({ agent, options, pin, primary, summary = agent.activity }: {
  agent: DockAgent; options: DockOptions; pin: boolean; primary: boolean; summary?: string;
}) {
  const { name, provider, waiting, unread } = agent;
  const avatar = pin ? cloneElement(agent.avatar, { spot: "pinned", size: 76, maxScale: 1.35 }) : agent.avatar;
  return <>
    <span className="dock-portrait" title="" data-room-target={agent.member ? agent.key : undefined}
      onDoubleClick={agent.properties ? () => agent.properties?.() : undefined}>
      {avatar}
      {primary && <StarFilled className="dock-star" aria-label="Primary Agent" />}
      <DockSignal waiting={waiting} unread={unread} />
    </span>
    <span className="dock-copy" title="">
      <span className="dock-identity">
        {options.names && <span className="dock-name">{name}</span>}
        {options.providers && <ProviderMark id={provider} size={16} className="dock-provider" />}
      </span>
      {!pin && options.activity && !waiting && !agent.opening && <span className="dock-summary">{summary}</span>}
      {options.models && agent.model && <span className="dock-summary">{agent.model}</span>}
      {!pin && waiting && <span className="dock-summary text-amber-700! dark:text-amber-300!">Waiting for Approval</span>}
      {agent.opening && <span className="dock-summary">Opening…</span>}
      {agent.error && <span className="text-destructive text-xs break-words whitespace-normal">{agent.error}</span>}
    </span>
  </>;
}

export function dockRow(agent: DockAgent, index: number, pin: boolean, actions: {
  options: DockOptions; pins: string[]; primary?: string; busy: boolean;
  prepare: ReturnType<typeof useMascotHop>["prepare"];
  setPin: (key: string, index: number | null) => void;
  newRoom: (key: string) => void; settings: () => void; close: () => void;
}, summary?: string, pinWidth?: number, disableDrag = false) {
  const { options, pins, primary, setPin, busy } = actions;
  const pinned = pins.includes(agent.key);
  const lead = primary === agent.key;
  const description = [
    sidebarTypeName(agent.type, agent.role),
    lead && "Primary Agent",
    agent.waiting ? "Waiting for Approval" : agent.unread && "New Activity",
  ].filter(Boolean).join(" · ");
  return (
    <AgentSidebarRow key={agent.key} name={agent.name} drag={{ id: dockId(agent, pin), index, disabled: busy || disableDrag }}
      pinWidth={pinWidth} pinPreview={<AgentFace agent={agent} options={options} pin primary={false} />}
      onHide={agent.hide} onProperties={agent.properties ? () => agent.properties?.("chat") : undefined}
      onDelete={agent.remove} busy={busy} pin={pin} pinned={pinned}
      onPin={() => setPin(agent.key, pinned ? null : pins.length)}
      onPrimary={lead ? undefined : () => setPin(agent.key, 0)}
      onRoom={agent.member ? () => actions.newRoom(agent.key) : undefined}
      onSidebarSettings={actions.settings}>
      <DockButton agent={agent} options={options} isActive={agent.active} disabled={agent.disabled} aria-label={agent.name}
        description={description}
        title={agent.title} data-testid={pin ? undefined : agent.testId}
        data-dock-key={agent.key} data-dock-motion={options.motion} data-pin={pin || undefined}
        className={cn("dock-button pointer-coarse:min-h-11", pin && "dock-pin")}
        onPointerMove={pin && options.motion ? (event) => {
          if (event.buttons || event.pointerType !== "mouse") return;
          // Tilt the portrait inside a stationary drop target. No React updates while tracking.
          const tile = event.currentTarget;
          const box = tile.getBoundingClientRect();
          const tilt = Math.round((event.clientX - box.left - box.width / 2) / 7);
          tile.style.setProperty("--dock-tilt", Math.max(-6, Math.min(6, tilt)) + "deg");
        } : undefined}
        onClick={async (event) => {
          const hop = actions.prepare(event.currentTarget, agent, options.motion);
          if (await agent.open()) {
            actions.close();
            hop?.();
          }
        }}>
        <AgentFace agent={agent} options={options} pin={pin} primary={lead} summary={summary} />
      </DockButton>
    </AgentSidebarRow>
  );
}

/** Keep the open chat and pending work visible without changing the saved order. */
export function FoldedAgents({ agents }: { agents: DockAgent[] }) {
  const active = agents.find((agent) => agent.active);
  const waiting = agents.find((agent) => agent.waiting);
  const unread = agents.find((agent) => agent.unread);
  const preview = new Set<DockAgent>();
  for (const agent of [active, waiting, unread, ...agents.slice(0, 3)]) {
    if (agent) preview.add(agent);
    if (preview.size === 3) break;
  }
  if (!preview.size) return null;
  return <span className="dock-stack">
    <span aria-hidden="true" className="dock-thumbnails flex -space-x-1.5">
      {Array.from(preview, (agent) =>
        <span key={agent.key} data-current={agent.active || undefined}>
          {cloneElement(agent.avatar, { spot: "folder", size: 26, maxScale: 1, animationPriority: "still" })}
        </span>)}
    </span>
    <DockSignal waiting={!!waiting} unread={!!unread} />
  </span>;
}

export function DockFolder({ title, name, count, collapsed, onToggle, children, previews, folderCount }: {
  title: string; name: string; count: ReactNode; collapsed: boolean; onToggle: () => void;
  children: ReactNode; previews: DockAgent[]; folderCount?: number;
}) {
  return <div className="dock-folder">
    <button type="button" onClick={onToggle} aria-expanded={!collapsed} title={title}
      className="dock-heading text-muted-foreground hover:text-foreground flex min-h-8 w-full items-center gap-2 rounded-lg px-2 text-xs pointer-coarse:min-h-11">
      <ArrowDownFilled className={cn("size-3 shrink-0 motion-safe:transition-transform", collapsed && "-rotate-90")} />
      <span className="min-w-0 truncate">{name}</span>
      <span className="ml-auto flex shrink-0 items-center gap-2">
        {collapsed && <FoldedAgents agents={previews} />}
        <span className="dock-count tabular-nums">{count}</span>
      </span>
    </button>
    {!collapsed && (folderCount === 0
      ? <p className="text-muted-foreground px-6 pb-2 text-xs">All pinned</p> : children)}
  </div>;
}

const labels: Record<keyof DockOptions, string> = {
  names: "Agent Names", activity: "Last Activity",
  providers: "Provider Icons", models: "Model Names", motion: "Dock Motion",
};

export function SidebarSettings({ dock, preview }: {
  dock: ReturnType<typeof useDockSettings>; preview?: DockAgent;
}) {
  const [draft, setDraft] = useState<DockOptions | null>(null);
  const [status, setStatus] = useState("");
  const [layoutDraft, setLayoutDraft] = useState<PinLayout | null>(null);
  const layout = layoutDraft ?? dock.layout;
  const options = draft ?? dock.options;
  const edit = (next: DockOptions) => {
    setDraft(next);
    setStatus("");
  };
  return <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4 sm:px-6">
    <div className="max-w-xl">
      <p className="text-muted-foreground mb-4 text-sm">Choose what appears in the sidebar on this device.</p>
      {preview && <div role="group" aria-label="Preview" data-dock-motion={options.motion}
        className="dock-button bg-muted/50 mb-3 flex items-center gap-3 rounded-xl p-3">
        <AgentFace agent={{ ...preview, properties: undefined, member: undefined }} options={options} pin={false} primary={false} />
      </div>}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
        <span className="text-sm font-medium">Pins per row</span>
        <div role="group" aria-label="Pins per row" className={segmentedTrack}>
          {(["auto", 2, 3, 4] as const).map((count) => <button key={count} type="button"
            className={segmentedItem(layout === count, "min-w-9 pointer-coarse:size-11")}
            onClick={() => { setLayoutDraft(count); setStatus(""); }} aria-pressed={layout === count}>
            {count === "auto" ? "Auto" : count}
          </button>)}
        </div>
      </div>
      <p className="text-muted-foreground my-2 text-xs">
        {Array.isArray(layout) && "Custom rows. "}Drag beside a pin to join its row or just below it to start a new one.
      </p>
      {(Object.keys(labels) as (keyof DockOptions)[]).map((key) =>
        <label key={key} className="flex min-h-12 cursor-pointer items-center justify-between gap-4 text-sm font-medium">
          {labels[key]}<Switch aria-label={labels[key]} checked={options[key]}
            onCheckedChange={(checked) => edit({ ...options, [key]: checked })} />
        </label>)}
      <div className="mt-4 flex items-center justify-between">
        <Button variant="ghost" onClick={() => { edit(dockDefaults); setLayoutDraft("auto"); }}>Reset Display</Button>
        <Button onClick={() => {
          const persisted = dock.save({ options, ...(layoutDraft !== null && { layout: layoutDraft }) });
          setLayoutDraft(null);
          setDraft(null);
          setStatus(persisted ? "Saved on this device." : "Storage unavailable. Changes apply in this window only.");
        }}>Save</Button>
      </div>
      <p className="text-muted-foreground mt-2 text-right text-xs" role="status">{status}</p>
    </div>
  </div>;
}
