import { agentNameSlug } from "@/components/agents/agent-name";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowCircleLeftFilled, BriefcaseFilled, LampChargeFilled } from "@aliimam/icons";
import type { AgentDefinition, AgentPoolEntry, AgentType, AgentTypeEntry, AgentSettingsApi, EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { useIsMobile } from "@/hooks/use-mobile";
import { useTimedToast } from "@/hooks/use-timed-toast";
import { AgentTypeFields, type AgentTypeDraft } from "./AgentTypes";
import type { ChoiceRow } from "./ChoiceList";

type Draft = AgentTypeDraft;
type SaveChoice = "copy" | "all";

const messageOf = (reason: unknown) => reason instanceof Error ? reason.message : String(reason);
const isConflict = (reason: unknown) => !!reason && typeof reason === "object" && "status" in reason && (reason as { status?: number }).status === 409;
const asDraft = (type: AgentType): Draft => ({
  name: type.name,
  description: type.description,
  section_order: [...type.section_order],
  enabled_sections: [...type.enabled_sections],
  tools: [...type.tools],
  skills: [...type.skills],
  sections: type.sections.map((section) => ({ ...section, provider_variants: section.provider_variants.map((variant) => ({ ...variant })) })),
});

/** "Today" for a same-day update, otherwise the date; empty when the engine sent no usable time. */
function lastUpdated(iso: string | undefined) {
  const date = iso ? new Date(iso) : null;
  if (!date || Number.isNaN(date.getTime())) return "";
  if (date.toDateString() === new Date().toDateString()) return "Today";
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function AgentTypeAssignment({ api, agent, agentName = agent, agentEntry, workspace, readOnly = false }: { api: AgentSettingsApi; agent: string; agentName?: string; agentEntry?: AgentPoolEntry; workspace: string; readOnly?: boolean }) {
  const personal = Boolean(agentEntry && (!agentEntry.roster || agentEntry.roster === "my-agents"));
  const [types, setTypes] = useState<AgentTypeEntry[]>([]);
  const [definition, setDefinition] = useState<AgentDefinition | null>(null);
  const [assignedType, setAssignedType] = useState<AgentType | null>(null);
  // Below lg the list and editor stack: show one at a time, the agent's type first (#3142).
  const narrow = useIsMobile(1024);
  const [showList, setShowList] = useState(false);
  const [viewedType, setViewedType] = useState<AgentType | null>(null);
  const [viewedSlug, setViewedSlugState] = useState<string | null>(null);
  const viewedSlugRef = useRef<string | null>(null);
  const setViewedSlug = useCallback((slug: string | null) => {
    viewedSlugRef.current = slug;
    setViewedSlugState(slug);
  }, []);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [creating, setCreating] = useState(false);
  const draftRevision = useRef(0);
  const [tools, setTools] = useState<ChoiceRow[]>([]);
  const [skills, setSkills] = useState<ChoiceRow[]>([]);
  const [providers, setProviders] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadSucceeded, setLoadSucceeded] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [saveOpen, setSaveOpen] = useState(false);
  const [sectionReset, setSectionReset] = useState(0);
  const [toast, setToast] = useTimedToast<{ message: string; undo: () => Promise<void> }>();
  const toastRevision = useRef(0);
  const showToast = (value: { message: string; undo: () => Promise<void> }) => {
    toastRevision.current += 1;
    setToast(value);
    return toastRevision.current;
  };
  const clearToast = (revision: number) => {
    if (toastRevision.current === revision) {
      toastRevision.current += 1;
      setToast(null);
    }
  };
  const undoInProgress = useRef(false);
  const [undoing, setUndoing] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setLoadFailed(false);
    setLoadSucceeded(false);
    setConflict(false);
    try {
      const [typeList, current] = await Promise.all([api.listAgentTypes(workspace), api.getAgentDefinition(agent, workspace)]);
      setTypes(typeList.types);
      setDefinition(current);
      const actualType = agentEntry ? (agentEntry.agent_type || agentEntry.agent || "default") : (current.type && !current.type_missing ? current.type : null);
      const initialSlug = actualType || typeList.types[0]?.slug;
      let initiallyAssigned: AgentType | null = null;
      let initiallyViewed: AgentType | null = null;
      if (actualType) {
        const loaded = await api.getAgentType(actualType, workspace);
        initiallyAssigned = loaded;
        if (loaded.slug === initialSlug) {
          initiallyViewed = loaded;
          setViewedSlug(initialSlug);
          setViewedType(loaded);
          setDraft(asDraft(loaded));
        }
      } else {
        setAssignedType(null);
      }
      setAssignedType(initiallyAssigned);
      if (!initiallyAssigned || initiallyAssigned.slug !== initialSlug) {
        if (initialSlug) {
          const loaded = await api.getAgentType(initialSlug, workspace);
          initiallyViewed = loaded;
          setViewedSlug(initialSlug);
          setViewedType(loaded);
          setDraft(asDraft(loaded));
        } else {
          setViewedType(null);
          setViewedSlug(null);
          setDraft(null);
        }
      }
      if (initiallyViewed) await loadEditorCatalogs(initiallyViewed);
      setLoadSucceeded(true);
    } catch (reason) {
      setError("Couldn't load Agent Types.");
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [api, agent, workspace, agentEntry?.name, agentEntry?.agent, agentEntry?.agent_type, agentEntry?.roster]);

  useEffect(() => { void load(); }, [load]);

  const loadEditorCatalogs = async (type: AgentType | null = viewedType) => {
    const profileRequest = typeof api.listProfiles === "function"
      ? api.listProfiles(workspace).catch(() => ({ profiles: [] }))
      : Promise.resolve({ profiles: [] });
    const [toolResult, skillResult, profileResult] = await Promise.all([
      api.listTools(), api.listSkills(workspace), profileRequest,
    ]);
    setTools(toolResult.tools.map((item) => ({ id: item.name, title: item.name, detail: item.description, icon: BriefcaseFilled })));
    setSkills(skillResult.skills.map((item) => ({ id: item.name, title: item.name, detail: item.description, icon: LampChargeFilled })));
    setProviders([...new Set([
      ...profileResult.profiles.map((profile) => profile.provider?.trim().toLowerCase() ?? "").filter(Boolean),
      ...(type?.sections ?? []).flatMap((section) => section.provider_variants.map((variant) => variant.provider.trim().toLowerCase())),
    ])].sort());
  };

  // The engine owns the agent counts: re-read them after any assignment change. A failed re-read leaves the
  // old counts but must not turn a saved assignment into an error.
  const refreshTypes = async () => {
    try {
      setTypes((await api.listAgentTypes(workspace)).types);
    } catch {
      // counts stay as they were
    }
  };

  // A saved agent keeps running its old type until it restarts: say both.
  const runningName = personal && agentEntry?.agent && assignedType && assignedType.slug !== agentEntry.agent
    ? types.find((item) => item.slug === agentEntry.agent)?.name ?? agentEntry.agent
    : null;

  const writeAssignment = async (slug: string | null) => {
    if (personal && agentEntry) {
      const saveMyAgent = (api as Partial<EngineApi>).saveMyAgent;
      if (!slug || !saveMyAgent) throw new Error("Choose an agent type with a bundle.");
      const name = agentNameSlug(agentEntry.name);
      if (!name) throw new Error("Use at least one letter or digit.");
      await saveMyAgent.call(api, name, { display_name: agentEntry.display_name || agentName, agent: slug }, workspace);
      return { type: slug };
    }
    return api.updateAgentDefinition(agent, { type: slug, scope: definition?.layer === "global" ? "global" : "project", workspace });
  };

  const assign = async (slug: string | null, undoMessage?: string) => {
    setSaving(true);
    setError(null);
    try {
      const saved = await writeAssignment(slug);
      setDefinition((current) => current ? { ...current, type: saved.type ?? slug, type_missing: false } : current);
      await refreshTypes();
      if (slug) setAssignedType(await api.getAgentType(slug, workspace));
      else if (!personal) setAssignedType(null);
      if (undoMessage && !personal) {
        const selectedName = types.find((item) => item.slug === slug)?.name ?? viewedType?.name ?? "Agent Type";
        let ownToastRevision = 0;
        ownToastRevision = showToast({ message: undoMessage.replace("{type}", selectedName), undo: async () => { await assign(definition?.type ?? null); clearToast(ownToastRevision); } });
      }
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };

  const chooseType = async (slug: string) => {
    setLoading(true);
    setError(null);
    setLoadFailed(false);
    try {
      const loaded = await api.getAgentType(slug, workspace);
      setCreating(false);
      setViewedType(loaded);
      setViewedSlug(slug);
      setDraft(asDraft(loaded));
      await loadEditorCatalogs(loaded);
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setLoading(false);
    }
  };

  const startCreateDraft = () => {
    setError(null);
    setLoadFailed(false);
    setCreating(true);
    setViewedType(null);
    setViewedSlug(null);
    draftRevision.current += 1;
    setDraft({ name: "New Agent Type", description: "", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] });
    void loadEditorCatalogs(null).catch((reason) => setError(messageOf(reason)));
  };

  const saveNewDraft = async () => {
    if (!draft) return;
    const revisionAtStart = draftRevision.current;
    const previouslyAssigned = definition?.type ?? null;
    setSaving(true);
    setError(null);
    try {
      const created = await api.createAgentType({
        name: draft.name,
        description: draft.description,
        section_order: draft.section_order,
        enabled_sections: draft.enabled_sections,
        tools: draft.tools,
        skills: draft.skills,
        sections: draft.sections,
      });
      setTypes((current) => [...current.filter((item) => item.slug !== created.slug), { ...created, agents: 0 }]);
      setViewedType(created);
      setViewedSlug(created.slug);
      setCreating(false);
      if (draftRevision.current === revisionAtStart) {
        draftRevision.current += 1;
        setDraft(asDraft(created));
        setSectionReset((current) => current + 1);
      }
      try {
        const saved = await writeAssignment(created.slug);
        setDefinition((current) => current ? { ...current, type: saved.type ?? created.slug, type_missing: false } : current);
        setAssignedType(created);
        await refreshTypes();
        let ownToastRevision = 0;
        ownToastRevision = showToast({ message: "New Agent Type Created", undo: async () => { await assign(previouslyAssigned); clearToast(ownToastRevision); } });
      } catch (reason) {
        setError(`Created ${created.name} (${created.slug}), but it remains unassigned: ${messageOf(reason)}`);
      }
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };

  const updateDraft = (change: Partial<Draft>) => {
    draftRevision.current += 1;
    setDraft((current) => current ? { ...current, ...change } : current);
  };

  const save = async (choice: SaveChoice) => {
    if (!draft) return;
    if (creating) {
      await saveNewDraft();
      return;
    }
    if (!viewedType) return;
    const revisionAtStart = draftRevision.current;
    const previouslyAssigned = definition?.type ?? null;
    setSaving(true);
    setError(null);
    setConflict(false);
    try {
      if (choice === "copy") {
        const created = await api.createAgentType({ ...draft, copy_from: viewedSlug ?? viewedType.slug });
        try {
          await writeAssignment(created.slug);
          setDefinition((current) => current ? { ...current, type: created.slug, type_missing: false } : current);
          await refreshTypes();
          setAssignedType(created);
          setViewedType(created);
          setViewedSlug(created.slug);
          if (draftRevision.current === revisionAtStart) {
            draftRevision.current += 1;
            setDraft(asDraft(created));
            setSectionReset((current) => current + 1);
          }
          let ownToastRevision = 0;
          ownToastRevision = showToast({ message: "New Agent Type Created", undo: async () => { await assign(previouslyAssigned); clearToast(ownToastRevision); } });
        } catch (reason) {
          setError(`Created ${created.name} (${created.slug}), but it remains unassigned: ${messageOf(reason)}`);
          setTypes((current) => [...current.filter((item) => item.slug !== created.slug), { ...created, agents: 0 }]);
        }
      } else {
        const saved = await api.updateAgentType(viewedSlug ?? viewedType.slug, { ...draft, base_version: viewedType.version });
        const previousVersion = viewedType.version;
        setViewedType(saved);
        if (assignedType?.slug === saved.slug) setAssignedType(saved);
        if (draftRevision.current === revisionAtStart) {
          draftRevision.current += 1;
          setDraft(asDraft(saved));
          setSectionReset((current) => current + 1);
        }
        setTypes((current) => current.map((item) => item.slug === saved.slug ? { ...item, name: saved.name, description: saved.description, version: saved.version } : item));
        let ownToastRevision = 0;
        ownToastRevision = showToast({ message: `Applied To All ${types.find((item) => item.slug === saved.slug)?.agents ?? 0} ${(types.find((item) => item.slug === saved.slug)?.agents ?? 0) === 1 ? "Agent" : "Agents"}`, undo: async () => {
          const revisionAtStart = draftRevision.current;
          try {
            const restored = await api.restoreAgentTypeVersion(saved.slug, previousVersion, { base_version: saved.version });
            if (viewedSlugRef.current === restored.slug) {
              setViewedType(restored);
              if (draftRevision.current === revisionAtStart) {
                draftRevision.current += 1;
                setDraft(asDraft(restored));
                setSectionReset((current) => current + 1);
              }
            }
            setTypes((current) => current.map((item) => item.slug === restored.slug
              ? { ...item, name: restored.name, description: restored.description, version: restored.version }
              : item));
            setAssignedType((current) => current?.slug === restored.slug ? restored : current);
            clearToast(ownToastRevision);
          } catch (reason) {
            if (isConflict(reason)) setConflict(true);
            else setError(messageOf(reason));
          }
        } });
      }
      setSaveOpen(false);
    } catch (reason) {
      if (isConflict(reason)) setConflict(true);
      else setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };

  const applyDraftToCopy = () => { void save("copy"); };
  const applyDraftToAll = () => { void save("all"); };
  const reload = async () => {
    if (!viewedType) return;
    setLoading(true);
    setError(null);
    try {
      const current = await api.getAgentType(viewedType.slug, workspace);
      setViewedType(current);
      setViewedSlug(viewedType.slug);
      if (assignedType?.slug === current.slug) setAssignedType(current);
      setDraft(asDraft(current));
      setConflict(false);
    } catch (reason) { setError(messageOf(reason)); }
    finally { setLoading(false); }
  };
  const runUndo = async () => {
    if (!toast || undoInProgress.current) return;
    undoInProgress.current = true;
    setUndoing(true);
    try { await toast.undo(); }
    finally {
      undoInProgress.current = false;
      setUndoing(false);
    }
  };

  if (loading) return <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} aria-hidden="true" /></div>;
  const count = viewedSlug ? types.find((item) => item.slug === viewedSlug)?.agents ?? 0 : 0;
  const viewedIsAssigned = viewedSlug === assignedType?.slug;
  const editorShown = Boolean(draft && (viewedType || creating));
  const listOnly = narrow && (showList || !editorShown);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      {error ? <div className="flex flex-col items-start gap-3"><p role="alert" className="text-destructive text-sm break-words">{error}</p>{loadFailed ? <Button type="button" size="sm" variant="outline" onClick={() => void load()}>Try Again</Button> : null}</div> : null}
      {conflict ? <div role="alert" className="flex flex-wrap items-center gap-3 text-sm"><span>This type changed elsewhere.</span><Button type="button" size="xs" variant="secondary" onClick={() => void reload()}>Reload Type</Button></div> : null}
      {runningName && assignedType ? <p role="status" className="text-muted-foreground text-sm">{agentName} runs {runningName} now. {assignedType.name} applies the next time {agentName} starts.</p> : null}
      {definition?.type_missing && !agentEntry ? <p role="status" className="text-sm">Type “{definition.type}” is missing. Choose an available type below.</p> : null}
      <div className="grid min-w-0 gap-6 lg:grid-cols-[minmax(10rem,13rem)_minmax(0,1fr)]">
        {!narrow || listOnly ? <section className="-ml-2.5 flex flex-col gap-px">
          <div className="px-2.5 pb-2"><h2 className="text-sm font-semibold">Types</h2>{loadSucceeded && types.length > 0 ? <p className="text-muted-foreground mt-1 text-xs">{types.length} Shared {types.length === 1 ? "Type" : "Types"}</p> : null}</div>
          {loadSucceeded && types.length === 0 ? <div className="px-2.5 py-2 text-sm">
            <p className="text-muted-foreground">No shared types yet.</p>
            {definition?.layer === "bundled" ? <div className="mt-4 grid gap-1">
              <h3 className="font-medium">Bundled Role</h3>
              <p>{definition.name || agent}</p>
              <p className="text-muted-foreground text-xs">This role is read-only here. Its prompt can be copied into a shared type from Session.</p>
            </div> : null}
          </div> : null}
          {types.map((item) => <button key={item.slug} type="button" data-testid="agent-type-choice" aria-pressed={viewedSlug === item.slug} disabled={saving} onClick={() => { setShowList(false); void chooseType(item.slug); }} className={cn("relative min-h-11 rounded-lg px-2.5 py-2 text-left", viewedSlug === item.slug ? "bg-foreground/[0.1]" : "hover:bg-foreground/[0.04]")}>
            <span className="block pr-14 text-sm font-medium">{item.name}</span>{assignedType?.slug === item.slug ? <span className="text-muted-foreground absolute top-2 right-2 font-mono text-xs">Current</span> : null}<span className="text-muted-foreground mt-0.5 block text-xs">{item.agents} {item.agents === 1 ? "Agent" : "Agents"}{assignedType?.slug === item.slug ? ` · Assigned To ${agentName}` : ""}</span>
          </button>)}
          <Button type="button" variant="secondary" size="sm" className="mt-2 w-fit px-2.5 pointer-coarse:min-h-11 pointer-coarse:min-w-11" disabled={saving || readOnly} onClick={() => { setShowList(false); startCreateDraft(); }}>New Agent Type</Button>
        </section> : null}
        {draft && (viewedType || creating) && !listOnly ? <section className="flex min-w-0 flex-col gap-3">{narrow ? <Button type="button" variant="ghost" size="sm" className="-ml-2 w-fit pointer-coarse:min-h-11" onClick={() => setShowList(true)}><ArrowCircleLeftFilled className="size-4" />All Agent Types</Button> : null}
          <div><h2 className="flex items-baseline justify-between gap-3 text-sm font-semibold">{creating ? "New Agent Type" : "Edit Agent Type"}{!creating && viewedIsAssigned ? <span className="text-muted-foreground font-mono text-xs font-normal">Current For {agentName}</span> : null}</h2><p className="text-muted-foreground mt-1 text-sm">Edit the role and shared settings for this agent type.</p>{!creating ? <p className="text-muted-foreground mt-1 text-xs">Used By {count} {count === 1 ? "Agent" : "Agents"}</p> : null}</div>
          <fieldset disabled={readOnly} className="min-w-0">
          <AgentTypeFields key={`${creating ? "new" : viewedSlug ?? "existing"}#${sectionReset}`} draft={draft} onChange={updateDraft} onEdit={() => { draftRevision.current += 1; }} providers={providers} tools={tools} skills={skills} resetSectionEdit={sectionReset} beforeSections={<>
            {!creating && !viewedIsAssigned && viewedType ? <Button type="button" size="sm" variant="secondary" className="w-fit pointer-coarse:min-h-11 pointer-coarse:min-w-11" disabled={saving} onClick={() => void assign(viewedSlug ?? viewedType.slug, `Using {type} For ${agentName}`)}>Use For {agentName}</Button> : null}
            <div className="mt-1 flex flex-wrap items-center justify-between gap-3">{!creating && viewedType ? <span className="text-muted-foreground text-xs">Version {viewedType.version}{lastUpdated(viewedType.updated_at) ? ` · Last Updated ${lastUpdated(viewedType.updated_at)}` : ""}</span> : null}<Button type="button" size="sm" className="pointer-coarse:min-h-11 pointer-coarse:min-w-11" disabled={saving} onClick={() => creating ? void saveNewDraft() : setSaveOpen(true)}>Save Agent Type</Button></div>
          </>} />
          </fieldset>
        </section> : null}
      </div>
      {toast ? <div role="status" className="bg-popover sticky bottom-1 flex items-center justify-center gap-3 rounded-xl px-4 py-2.5 text-sm shadow-lg"><span>{toast.message}</span><Button type="button" size="xs" variant="ghost" disabled={undoing || readOnly} onClick={() => void runUndo()}>Undo</Button></div> : null}
      <Dialog open={saveOpen} onOpenChange={setSaveOpen}><DialogContent className="rounded-xl sm:max-w-[min(34rem,calc(100vw-2rem))]"><DialogHeader><DialogTitle>Save Agent Type Changes</DialogTitle><DialogDescription>Choose how these changes should be applied.</DialogDescription></DialogHeader><div className="grid gap-2">
        <button type="button" onClick={applyDraftToCopy} disabled={saving || readOnly} className="rounded-xl bg-foreground/[0.035] p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"><span className="block text-sm font-medium">Create a New Agent Type</span><span className="text-muted-foreground mt-1 block text-xs">Only {agentName} changes. {viewedType?.name} stays as it is.</span></button>
        <button type="button" onClick={applyDraftToAll} disabled={saving || readOnly} className="rounded-xl bg-foreground/[0.035] p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"><span className="block text-sm font-medium">Apply To All {count} {count === 1 ? "Agent" : "Agents"}</span><span className="text-muted-foreground mt-1 block text-xs">Updates the {viewedType?.name} type and all assigned agents.</span></button>
      </div><DialogFooter><Button type="button" variant="secondary" onClick={() => setSaveOpen(false)}>Cancel</Button></DialogFooter></DialogContent></Dialog>
    </div>
  );
}
