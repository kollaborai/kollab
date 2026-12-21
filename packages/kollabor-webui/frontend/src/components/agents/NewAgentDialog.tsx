import { agentNameSlug } from "@/components/agents/agent-name";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import type { AgentBundleEntry, AgentPoolEntry, AgentType, AgentTypeEntry, EngineApi, ModelChoice, Profile } from "@/api";
import { ModelPicker } from "@/components/shell/ModelPicker";
import { WorkspacePicker } from "@/components/shell/WorkspacePicker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { HoverHelp } from "@/components/ui/hover-help";
import { cn } from "@/lib/utils";

export type NewAgentPick = { agent: string; identity?: string };

/** Build an Agent from a startable Agent Type and the current New Session controls. */
export function NewAgentDialog({
  api, open, onOpenChange, trigger, bundles, bundlesError, onRetryBundles, runningNames, workspacePath, onWorkspaceChange,
  profiles, selectedProfile, selectedModel, selectedEffort, onModelPick, busy, creationError,
  onStart, onLaunchTeam, onManageProfiles, agents = [],
}: {
  api: EngineApi;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  trigger?: ReactNode;
  bundles: readonly AgentBundleEntry[];
  bundlesError?: boolean;
  onRetryBundles?: () => void;
  runningNames: readonly string[];
  agents?: readonly AgentPoolEntry[];
  workspacePath: string;
  onWorkspaceChange: (path: string) => void;
  profiles: readonly Profile[];
  selectedProfile: string;
  selectedModel: string;
  selectedEffort: string;
  onModelPick: (choice: ModelChoice) => void;
  busy: boolean;
  creationError?: string | null;
  onStart: (pick: NewAgentPick) => Promise<boolean>;
  onLaunchTeam: () => void;
  onManageProfiles: () => void;
}) {
  const [name, setName] = useState("");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState("");
  const [types, setTypes] = useState<AgentTypeEntry[] | null>(null);
  const [detail, setDetail] = useState<AgentType | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [retry, setRetry] = useState(0);
  const [attempted, setAttempted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [saveError, setSaveError] = useState("");
  const locked = busy || submitting;
  const folder = workspacePath.trim();

  useEffect(() => {
    if (!open) return;
    setName("");
    setQuery("");
    setAttempted(false);
    setSaveError("");
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let stale = false;
    setTypes(null);
    setLoadError(false);
    setSelected("");
    api.listAgentTypes(folder).then(
      (result) => { if (!stale) setTypes(result.types || []); },
      () => { if (!stale) setLoadError(true); },
    );
    return () => { stale = true; };
  }, [api, folder, open, retry]);

  useEffect(() => {
    setDetail(null);
    if (!open || !selected) return;
    let stale = false;
    api.getAgentType(selected, folder).then(
      (result) => { if (!stale) setDetail(result); },
      () => {},
    );
    return () => { stale = true; };
  }, [api, folder, open, selected]);

  const groups = useMemo(() => {
    const byBundle = new Map(bundles.map((bundle) => [bundle.name, bundle]));
    const grouped = new Map<string, AgentTypeEntry[]>();
    const search = query.trim().toLocaleLowerCase();
    for (const type of types ?? []) {
      const bundle = byBundle.get(type.slug);
      if (!bundle) continue;
      if (search && !`${type.name} ${type.description} ${type.slug} ${bundle.division || ""}`.toLocaleLowerCase().includes(search)) continue;
      const division = bundle.division?.trim() || "Other";
      grouped.set(division, [...(grouped.get(division) ?? []), type]);
    }
    return [...grouped].sort(([a], [b]) => a === "Other" ? 1 : b === "Other" ? -1 : a.localeCompare(b));
  }, [bundles, query, types]);
  const startable = (types ?? []).some((type) => bundles.some((bundle) => bundle.name === type.slug));
  const trimmedName = name.trim();
  const slug = agentNameSlug(trimmedName);
  const nameError = trimmedName && !slug
    ? "Use at least one letter or digit."
    : slug && runningNames.some((running) => agentNameSlug(running) === slug)
      ? `An agent named ${trimmedName} is already running in this folder.`
      : "";
  const existing = agents.find((agent) => agent.name === slug && agent.roster === "my-agents" && !agent.active);
  const selectedName = types?.find((type) => type.slug === selected)?.name;
  const canStart = Boolean(selected && bundles.some((bundle) => bundle.name === selected) && !nameError && !locked);
  const count = (items: string[], label: string) => items.includes("*") ? `All ${label}s` : `${items.length} ${label}${items.length === 1 ? "" : "s"}`;

  const start = async () => {
    if (!canStart) return;
    setAttempted(true);
    setSubmitting(true);
    try {
      setSaveError("");
      const saved = trimmedName ? await api.saveMyAgent(slug, { display_name: trimmedName, agent: selected }, folder) : null;
      const pick: NewAgentPick = { agent: selected, ...(saved ? { identity: saved.ref } : {}) };
      if (await onStart(pick)) onOpenChange(false);
    } catch (reason) {
      setSaveError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setSubmitting(false);
    }
  };
  const closeThen = (action: () => void) => {
    onOpenChange(false);
    requestAnimationFrame(action);
  };

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!locked) onOpenChange(next); }}>
      {trigger}
      <DialogContent
        showCloseButton={false}
        aria-describedby="new-agent-description"
        onEscapeKeyDown={(event) => { if (locked) event.preventDefault(); }}
        onPointerDownOutside={(event) => { if (locked) event.preventDefault(); }}
        className="flex max-h-[min(48rem,calc(100dvh-2rem))] max-w-xl flex-col gap-0 overflow-hidden rounded-xl p-0 max-sm:inset-0 max-sm:h-[100dvh] max-sm:max-h-none max-sm:max-w-none max-sm:translate-x-0 max-sm:translate-y-0 max-sm:rounded-none max-sm:border-0"
      >
        <DialogHeader className="shrink-0 px-5 pt-5 pb-3 text-left">
          <DialogTitle>New Agent</DialogTitle>
          <DialogDescription id="new-agent-description" className="sr-only">Choose a name, Agent Type, folder, model and effort.</DialogDescription>
        </DialogHeader>
        <fieldset disabled={locked} className="min-h-0 min-w-0 flex-1 overflow-y-auto px-5 pb-3">
          <div className="grid min-w-0 gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="new-agent-name">Name</Label>
              <Input id="new-agent-name" disabled={locked} placeholder="Next Free Name" value={name} onChange={(event) => setName(event.target.value)} aria-invalid={Boolean(nameError)} aria-describedby={nameError ? "new-agent-name-error" : undefined} className="max-sm:min-h-11" />
              {nameError ? <p id="new-agent-name-error" role="alert" className="text-destructive text-xs break-words">{nameError}</p> : null}
              {existing && selectedName && existing.agent !== selected ? <p className="text-muted-foreground text-xs break-words">{trimmedName} exists; starting it changes its type to {selectedName}.</p> : null}
            </div>
            <div className="grid min-w-0 gap-1.5">
              <Label htmlFor="new-agent-search">Type</Label>
              <Input id="new-agent-search" disabled={locked} aria-label="Search Agent Types" placeholder="Search Agent Types" value={query} onChange={(event) => setQuery(event.target.value)} className="max-sm:min-h-11" />
              <div aria-label="Agent Types" className="max-h-56 min-h-20 overflow-y-auto">
                {loadError || bundlesError ? (
                  <div className="text-muted-foreground flex items-center justify-between gap-3 py-2 text-sm">
                    <span>Could not load Agent Types.</span>
                    <Button type="button" variant="outline" size="sm" className="max-sm:min-h-11" onClick={() => { onRetryBundles?.(); setRetry((value) => value + 1); }}>Try Again</Button>
                  </div>
                ) : !types ? <p className="text-muted-foreground py-2 text-sm">Loading Agent Types…</p>
                  : !startable ? <p className="text-muted-foreground py-2 text-sm">No Agent Types yet.</p>
                  : groups.length === 0 ? <p className="text-muted-foreground py-2 text-sm">No matching Agent Types.</p>
                  : groups.map(([division, rows]) => (
                    <div key={division} role="group" aria-label={division}>
                      <p className="text-muted-foreground px-2 pt-2 pb-1 text-xs font-medium">{division}</p>
                      {rows.map((type) => (
                        <button key={type.slug} type="button" aria-pressed={selected === type.slug} onClick={() => setSelected(type.slug)} className={cn("hover:bg-accent focus-visible:ring-ring flex min-h-11 w-full min-w-0 flex-col justify-center rounded-lg px-2 py-1.5 text-left outline-none focus-visible:ring-2", selected === type.slug && "bg-accent")}>
                          <span className="w-full truncate text-sm font-medium">{type.name}</span>
                          {type.description ? <span className="text-muted-foreground w-full truncate text-xs">{type.description}</span> : null}
                        </button>
                      ))}
                    </div>
                  ))}
              </div>
              {detail && detail.slug === selected ? <p className="text-muted-foreground px-2 text-xs">{count(detail.tools, "Tool")} · {count(detail.skills, "Skill")}</p> : null}
            </div>
            <div className="grid min-w-0 gap-1.5">
              <Label htmlFor="new-session-workspace">Folder</Label>
              <WorkspacePicker api={api} value={workspacePath} onChange={onWorkspaceChange} className="max-sm:min-h-11" />
            </div>
            <div className="grid min-w-0 gap-1.5">
              <Label htmlFor="new-session-model">Model and Effort</Label>
              <ModelPicker id="new-session-model" api={api} profiles={profiles} value={{ profile: selectedProfile, model: selectedModel, effort: selectedEffort }} onPick={onModelPick} disabled={!profiles.length || locked} folder={folder} className="max-sm:min-h-11" />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="ghost" size="sm" className="max-sm:min-h-11" onClick={() => closeThen(onLaunchTeam)}>Launch a Team</Button>
              <HoverHelp side="bottom" align="start" text="A profile picks the provider, model and endpoint a new session talks to.">
                <Button type="button" variant="ghost" size="sm" className="max-sm:min-h-11" onClick={() => closeThen(onManageProfiles)}>Manage Profiles</Button>
              </HoverHelp>
            </div>
          </div>
        </fieldset>
        {saveError ? <p role="alert" className="text-destructive px-5 pb-2 text-sm break-words">{saveError}</p> : null}
        {attempted && creationError ? <p role="alert" className="text-destructive px-5 pb-2 text-sm break-words whitespace-pre-wrap">{creationError}</p> : null}
        <DialogFooter className="shrink-0 border-t px-5 py-3 max-sm:flex-row max-sm:justify-end">
          <Button type="button" variant="outline" disabled={locked} className="max-sm:min-h-11" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="button" disabled={!canStart} className="max-sm:min-h-11" onClick={() => void start()}>{locked ? "Starting Agent…" : "Start Agent"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
