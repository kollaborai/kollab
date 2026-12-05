import { BrushFilled, LampChargeFilled, PlayCircleFilled } from "@aliimam/icons";
import type { SettingsArea } from "@/components/shell/SettingsShell";

export type AgentSettingsTab = "appearance" | "session" | "skills";

/** Areas implemented in this part of Agent Settings. */
export const AGENT_SETTINGS_TABS: readonly SettingsArea<AgentSettingsTab>[] = [
  { id: "appearance", label: "Appearance", icon: BrushFilled },
  { id: "session", label: "Session", icon: PlayCircleFilled },
  { id: "skills", label: "Skills", icon: LampChargeFilled },
];
