import { useState } from "react";
import type { EngineApi, Loadout, Persona } from "@/api";
import { bundleName } from "@/components/panels/panel-model";
import { WorkspacePicker } from "@/components/shell/WorkspacePicker";
import { Button } from "@/components/ui/button";
import { DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { LoadoutOption } from "@/components/agents/LoadoutOption";

/** Select value for Default. Profile values carry a prefix, so a Profile named "default" never collides with it. */
export const DEFAULT_CHOICE = "default";
export const profileChoice = (name: string) => `profile:${name}`;

/** The session fields a Profile select value launches with. */
export function launchProfileFields(choice: string): { profile: string | undefined; use_default_profile: boolean } {
  if (choice === DEFAULT_CHOICE) return { profile: undefined, use_default_profile: true };
  return { profile: choice.slice("profile:".length), use_default_profile: false };
}

export function LaunchAgentSheet({
  api,
  persona,
  folder,
  onFolderChange,
  loadouts,
  onLaunched,
}: {
  api: EngineApi;
  persona: Persona;
  folder: string;
  onFolderChange: (folder: string) => void;
  loadouts: Loadout[];
  onLaunched: () => void;
}) {
  const [selectedProfile, setSelectedProfile] = useState(DEFAULT_CHOICE);
  const [launching, setLaunching] = useState(false);
  const [error, setError] = useState("");
  const selectedLoadout = loadouts.find((entry) => profileChoice(entry.name) === selectedProfile);

  const launch = async () => {
    if (launching) return;
    setLaunching(true);
    setError("");
    try {
      const target = folder || (await api.listWorkspaces()).home.path;
      await api.createSession({
        agent: persona.agent || undefined,
        identity: persona.roster ? `${persona.roster}/${persona.name}` : persona.name,
        ...launchProfileFields(selectedProfile),
        workspace: target,
      });
      onLaunched();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setLaunching(false);
    }
  };

  return (
    <div data-launch-agent-sheet className="flex min-h-0 flex-1 flex-col">
      <DialogHeader className="px-5 pt-4 pb-3 text-left">
        <DialogTitle>Launch {persona.display_name}</DialogTitle>
        <DialogDescription className="text-muted-foreground">
          {persona.role || "Agent"} · {bundleName(persona.agent)} type
        </DialogDescription>
      </DialogHeader>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 pb-4">
        <div className="grid grid-cols-[4.75rem_minmax(0,1fr)] items-center gap-x-3 gap-y-2.5">
          <Label htmlFor="agent-launch-folder" className="text-muted-foreground text-xs font-normal">Folder</Label>
          <WorkspacePicker id="agent-launch-folder" api={api} value={folder} onChange={onFolderChange} />
          <Label htmlFor="agent-launch-profile" className="text-muted-foreground text-xs font-normal">Profile</Label>
          <Select disabled={launching} value={selectedProfile} onValueChange={setSelectedProfile}>
            <SelectTrigger id="agent-launch-profile" className="min-h-11 w-full pointer-coarse:min-h-11">
              <SelectValue>
                {selectedLoadout ? <LoadoutOption loadout={selectedLoadout} /> : "Default"}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={DEFAULT_CHOICE}>Default</SelectItem>
              {loadouts.map((entry) => (
                <SelectItem key={entry.name} value={profileChoice(entry.name)}>
                  <LoadoutOption loadout={entry} />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <p className="text-muted-foreground text-xs">
          Pick any Profile. Default starts it on the Profile marked Default in Settings › Providers.
        </p>
        {error ? <p role="alert" className="text-destructive text-sm break-words">{error}</p> : null}
      </div>
      <DialogFooter className="bg-foreground/[0.04] shrink-0 px-5 py-3">
        <Button type="button" disabled={launching} onClick={() => void launch()} className="pointer-coarse:min-h-11">
          {launching ? "Launching…" : "Launch Agent"}
        </Button>
      </DialogFooter>
    </div>
  );
}
