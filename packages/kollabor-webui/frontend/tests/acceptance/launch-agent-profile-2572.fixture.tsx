import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import type { EngineApi, Persona } from "@/api";
import { LaunchAgentSheet } from "@/components/agents/LaunchAgentSheet";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import "../../src/styles.css";

const persona: Persona = {
  name: "lapis",
  roster: "studio",
  display_name: "Lapis",
  avatar: { kind: "gem" },
  color: [36, 117, 190],
  agent: "planner",
  role: "Lead",
  personality: "",
  skills: [],
  profile: "",
  prompt: "",
  caste: "planner",
  role_aliases: [],
};

const api = {
  listWorkspaces: async () => ({
    home: { path: "/home/marco/dev/app", name: "~/dev/app", live: false },
    recent: [{ path: "/work/demo", name: "Demo", live: false }],
  }),
  browseWorkspace: async (path: string) => ({ path, name: "app", parent: "/home/marco/dev", dirs: [] }),
  createSession: async () => ({ session_id: "test" }),
} as unknown as EngineApi;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Dialog open>
      <DialogContent className="flex max-h-[min(92vh,calc(100dvh-2*var(--safe-top)))] flex-col gap-0 overflow-hidden p-0 sm:max-w-[min(48rem,calc(100%-2rem))] [&:has([data-launch-agent-sheet])]:h-[min(48rem,calc(100dvh-2*var(--safe-top)))]">
        <LaunchAgentSheet
          api={api}
          persona={persona}
          folder="/home/marco/dev/app"
          onFolderChange={() => {}}
          loadouts={[
            { name: "Opus Max", provider_profile: "Anthropic API", model: "claude-opus-5-5", effort: "max" },
            { name: "Sonnet Fast", provider_profile: "OpenAI", model: "gpt-6", effort: "low" },
          ]}
          onLaunched={() => {}}
        />
      </DialogContent>
    </Dialog>
  </StrictMode>,
);
