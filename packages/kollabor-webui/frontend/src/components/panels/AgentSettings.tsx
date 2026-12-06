import { BriefcaseFilled, BrushFilled, LampChargeFilled, PlayCircleFilled, UserTagFilled } from "@aliimam/icons";
import type { SettingsArea } from "@/components/shell/SettingsShell";

export type AgentSettingsTab = "appearance" | "session" | "agent-type" | "tools" | "skills";

/** Areas implemented in this part of Agent Settings. */
export const AGENT_SETTINGS_TABS: readonly SettingsArea<AgentSettingsTab>[] = [
  { id: "appearance", label: "Appearance", icon: BrushFilled },
  { id: "session", label: "Session", icon: PlayCircleFilled },
  { id: "agent-type", label: "Agent Type", icon: UserTagFilled },
  { id: "tools", label: "Tools", icon: BriefcaseFilled },
  { id: "skills", label: "Skills", icon: LampChargeFilled },
];
