import { type CSSProperties, type ElementType, type ReactElement, useRef, useState } from "react";
import { HoverCard as HoverCardPrimitive } from "radix-ui";
import { useHoverCardOpenChange } from "@/components/shell/useHoverCardOpenChange";
import { SIDEBAR_BREAKPOINT, useIsMobile } from "@/hooks/use-mobile";
import {
  CategoryFilled,
  CloseCircleFilled,
  Code1Filled,
  CodeFilled,
  CpuFilled,
  DollarCircleFilled,
  ElectricityFilled,
  EyeSlashFilled,
  GalleryFilled,
  Hierarchy2Filled,
  MessageAddFilled,
  MessageQuestionFilled,
  MessageTextFilled,
  EraserFilled,
  Microphone2Filled,
  MicrophoneSlashFilled,
  PeopleFilled,
  Profile2userFilled,
  RoutingFilled,
  Setting2Filled,
  ShieldSlashFilled,
  ShieldTickFilled,
  SpeedometerFilled,
  UserAddFilled,
} from "@aliimam/icons";

type CardIcon = ElementType<{ className?: string; style?: CSSProperties }>;

export type MenuCard = { title: string; description: string; icon: CardIcon; color: string };

/** One accent per group of menu rows: what the agent shows, how this session runs, tools, settings. */
export const MENU_COLORS = { view: "#22d3ee", session: "#78be21", tool: "#a1a1aa", settings: "#a0927b" } as const;

/**
 * Card copy for every session panel menu row. Each icon is the glyph the row itself shows. Plugin rows build
 * theirs from the plugin's own label and icon (surfaces.tsx).
 */
export const MENU_CARDS = {
  chat: {
    title: "Chat",
    description: "The conversation with this agent. Send messages, answer its approval prompts, and read replies as they stream in.",
    icon: MessageTextFilled,
    color: MENU_COLORS.view,
  },
  trajectory: {
    title: "Trajectory",
    description: "Every turn this agent took, step by step: its messages, tool calls and their results, kept live while the session runs.",
    icon: RoutingFilled,
    color: MENU_COLORS.view,
  },
  code: {
    title: "Code Editor",
    description: "The agent's folder in an editor docked beside the chat. Explorer, search, split panes and quick open, without leaving the thread.",
    icon: CodeFilled,
    color: MENU_COLORS.view,
  },
  git: {
    title: "Git",
    description: "Source control for the agent's folder. See what changed and open each file as a diff against the last commit.",
    icon: Hierarchy2Filled,
    color: MENU_COLORS.view,
  },
  terminal: {
    title: "Terminal",
    description: "A shell in the agent's folder, run by the agent's own computer. One tab per terminal; press the shortcut again to go back to Chat.",
    icon: Code1Filled,
    color: MENU_COLORS.view,
  },
  gallery: {
    title: "Gallery",
    description: "What was sent to this agent and what it produced: images and other media from the conversation, in one place.",
    icon: GalleryFilled,
    color: MENU_COLORS.view,
  },
  model: {
    title: "Model",
    description: "The profile, model and effort this agent runs on. Pick another from every set-up provider, search them, or star the ones you use.",
    icon: CpuFilled,
    color: MENU_COLORS.session,
  },
  approval: {
    title: "Approval Mode",
    description: "How much this agent may do before it asks you. Confirm All asks before every tool; Trust All never asks.",
    icon: ShieldTickFilled,
    color: MENU_COLORS.session,
  },
  approvalOpen: {
    title: "Approval Mode",
    description: "Trust All: this agent runs every tool without asking you first. Pick another mode to have it ask again.",
    icon: ShieldSlashFilled,
    color: "#f59e0b",
  },
  spendLimit: {
    title: "Spend Limit",
    description: "The most this agent may spend in one chat. It pauses there until you raise the limit.",
    icon: DollarCircleFilled,
    color: MENU_COLORS.session,
  },
  mcp: {
    title: "MCP Servers",
    description: "The MCP servers this agent can use and whether each one is connected. The count is connected out of total.",
    icon: ElectricityFilled,
    color: MENU_COLORS.tool,
  },
  clearHistory: {
    title: "Clear History",
    description: "Remove this conversation's messages from its history. The active session stays open.",
    icon: EraserFilled,
    color: MENU_COLORS.session,
  },
  online: {
    title: "Who Is Online",
    description: "Agents on your hub right now, and how to send one a message.",
    icon: Profile2userFilled,
    color: MENU_COLORS.tool,
  },
  settings: {
    title: "Settings",
    description: "App and agent settings in one dialog: agent types, Providers, configuration, network, voice, plugins, prompts and schedules.",
    icon: Setting2Filled,
    color: MENU_COLORS.settings,
  },
  newChat: {
    title: "New Chat",
    description: "Start a fresh conversation with this agent. The last chat is saved in history and can be reopened.",
    icon: MessageAddFilled,
    color: MENU_COLORS.session,
  },
  context: {
    title: "Context",
    description: "How full this agent's context window is and when it compacts. Open it to move the threshold or compact now.",
    icon: SpeedometerFilled,
    color: MENU_COLORS.session,
  },
  // Left sidebar: the header's Agent and Agents buttons, then the footer row.
  sessionOptions: {
    title: "Agent",
    description: "Start one agent: pick who it is, its type, model and folder, then Start Session. Launch a team or manage profiles from here too.",
    icon: UserAddFilled,
    color: MENU_COLORS.settings,
  },
  hiddenAgents: {
    title: "Hidden Agents",
    description: "Agents you hid from this list, hidden in every window and browser. Show one again, or show them all.",
    icon: EyeSlashFilled,
    color: MENU_COLORS.tool,
  },
  apps: {
    title: "Apps",
    description: "A catalog of MCP servers, skills and CLIs to add to this agent, and the ones it already has.",
    icon: CategoryFilled,
    color: MENU_COLORS.tool,
  },
  agents: {
    title: "Agents",
    description: "What this folder can start: rosters of agents, and teams that start several together.",
    icon: PeopleFilled,
    color: MENU_COLORS.session,
  },
  help: {
    title: "Help",
    description: "Learn: short guides to Kollab, with the commands to run. What’s New: release notes for every version, newest first. Support and Privacy Policy open kollabor.ai in your browser.",
    icon: MessageQuestionFilled,
    color: MENU_COLORS.view,
  },
  // The composer's microphone and its X: what a press does now. The Talk card also says where the voice goes.
  voiceTalk: {
    title: "Talk",
    description: "Talk instead of typing.",
    icon: Microphone2Filled,
    color: MENU_COLORS.session,
  },
  voiceSetup: {
    title: "Voice Is Setting Up",
    description: "Press to see the setup again.",
    icon: Microphone2Filled,
    color: MENU_COLORS.session,
  },
  voiceMute: {
    title: "Mute",
    description: "Kollab hears you now.",
    icon: Microphone2Filled,
    color: MENU_COLORS.session,
  },
  voiceUnmute: {
    title: "Unmute",
    description: "Kollab cannot hear you now.",
    icon: MicrophoneSlashFilled,
    color: MENU_COLORS.session,
  },
  voiceOff: {
    title: "Turn Voice Off",
    description: "You can keep typing.",
    icon: CloseCircleFilled,
    color: MENU_COLORS.session,
  },
} as const satisfies Record<string, MenuCard>;

/**
 * A menu row's hover card: icon, title and shortcut over a big faded copy of the same glyph, then what the row
 * does. `children` is the row itself (it must take a ref); the card adds no wrapper element. Touch screens never
 * hover, so they never see it, and the narrow-screen sheet goes without. `off` keeps the card shut, for a row
 * whose own popup is open.
 */
export function MenuHoverCard({
  card,
  shortcut,
  status,
  side = "left",
  off,
  children,
}: {
  card: MenuCard;
  shortcut?: string;
  /** A live line under the description, such as a plugin row's count hint. */
  status?: string;
  side?: "top" | "right" | "bottom" | "left";
  off?: boolean;
  children: ReactElement;
}) {
  const Icon = card.icon;
  const [open, setOpen] = useState(false);
  const pressed = useRef(false);
  const onOpenChange = useHoverCardOpenChange((next) => setOpen(next && !pressed.current));
  // Below the sidebar breakpoint the menu lives in a sheet across most of the screen: a card beside it would
  // run off the edge and under the sheet, so the rows go without.
  const narrow = useIsMobile(SIDEBAR_BREAKPOINT);
  if (narrow) return children;
  return (
    <HoverCardPrimitive.Root openDelay={220} closeDelay={120} open={open && !off} onOpenChange={onOpenChange}>
      {/* Pressing the row shuts its card until the pointer comes back for a new hover. The pointer-enter and the
          press's focus each start Radix's open timer and only the second is ever cleared, so the first would open
          the card under the dialog the row opens; the focus handed back when that dialog closes would too. */}
      <HoverCardPrimitive.Trigger
        asChild
        onPointerEnter={() => {
          pressed.current = false;
        }}
        onPointerDown={() => {
          pressed.current = true;
          setOpen(false);
        }}
      >
        {children}
      </HoverCardPrimitive.Trigger>
      <HoverCardPrimitive.Portal>
        <HoverCardPrimitive.Content
          side={side}
          align="center"
          sideOffset={10}
          collisionPadding={12}
          className="bg-sidebar text-sidebar-foreground shadow-2xl data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 relative z-50 w-80 max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-xl p-4 outline-hidden"
        >
          <span aria-hidden="true" className="pointer-events-none absolute -right-10 -bottom-10" style={{ color: card.color, opacity: 0.1 }}>
            <Icon className="size-40" />
          </span>
          <span className="relative block">
            <span className="mb-1.5 flex items-center gap-2">
              <Icon className="size-4 shrink-0" style={{ color: card.color }} />
              <span className="text-sm font-bold tracking-tight">{card.title}</span>
              {shortcut ? (
                <kbd className="bg-foreground/[0.08] text-muted-foreground ml-auto shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[11px]">{shortcut}</kbd>
              ) : null}
            </span>
            <span className="text-muted-foreground block text-xs leading-relaxed">{card.description}</span>
            {status ? <span className="text-muted-foreground/80 mt-2 block text-[11px] leading-relaxed">{status}</span> : null}
          </span>
        </HoverCardPrimitive.Content>
      </HoverCardPrimitive.Portal>
    </HoverCardPrimitive.Root>
  );
}
