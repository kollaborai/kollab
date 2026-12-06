import { BriefcaseFilled, BrushFilled, LampChargeFilled, PlayCircleFilled } from "@aliimam/icons";
import type { SettingsArea } from "@/components/shell/SettingsShell";

export type AgentSettingsTab = "appearance" | "session" | "tools" | "skills";

/** Areas implemented in this part of Agent Settings. */
export const AGENT_SETTINGS_TABS: readonly SettingsArea<AgentSettingsTab>[] = [
  { id: "appearance", label: "Appearance", icon: BrushFilled },
  { id: "session", label: "Session", icon: PlayCircleFilled },
  { id: "tools", label: "Tools", icon: BriefcaseFilled },
  { id: "skills", label: "Skills", icon: LampChargeFilled },
];
