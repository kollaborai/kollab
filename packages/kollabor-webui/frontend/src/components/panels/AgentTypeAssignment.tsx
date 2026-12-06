import { useCallback, useEffect, useState } from "react";
import { BriefcaseFilled, LampChargeFilled } from "@aliimam/icons";
import type { AgentDefinition, AgentType, AgentTypeEntry, AgentTypeSection, EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { ChoiceList, type ChoiceRow } from "./ChoiceList";

type Draft = Pick<AgentType, "name" | "description" | "section_order" | "enabled_sections" | "tools" | "skills" | "sections">;
type SaveChoice = "copy" | "all";
type Version = { version: number; updated_at: string };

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

export function AgentTypeAssignment({ api, agent, workspace }: { api: EngineApi; agent: string; workspace: string }) {
  const [types, setTypes] = useState<AgentTypeEntry[]>([]);
  const [definition, setDefinition] = useState<AgentDefinition | null>(null);
  const [assignedType, setAssignedType] = useState<AgentType | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [tools, setTools] = useState<ChoiceRow[]>([]);
  const [skills, setSkills] = useState<ChoiceRow[]>([]);
  const [providers, setProviders] = useState<string[]>([]);
  const [providerVariant, setProviderVariant] = useState("all");
  const [versions, setVersions] = useState<Version[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [saveOpen, setSaveOpen] = useState(false);
  const [toast, setToast] = useState<{ message: string; undo: () => Promise<void> } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setConflict(false);
    try {
      const [typeList, current] = await Promise.all([api.listAgentTypes(workspace), api.getAgentDefinition(agent, workspace)]);
      setTypes(typeList.types);
      setDefinition(current);
      if (current.type && !current.type_missing) {
        const [loaded, history] = await Promise.all([api.getAgentType(current.type, workspace), api.listAgentTypeVersions(current.type)]);
        setAssignedType(loaded);
        setVersions(history.versions);
      } else {
        setAssignedType(null);
        setVersions([]);
      }
      setDraft(null);
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setLoading(false);
    }
  }, [api, agent, workspace]);

  useEffect(() => { void load(); }, [load]);

  const loadEditorCatalogs = async () => {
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
      ...(assignedType?.sections ?? []).flatMap((section) => section.provider_variants.map((variant) => variant.provider.trim().toLowerCase())),
    ])].sort());
  };

  const assign = async (slug: string | null, undoMessage?: string) => {
    setSaving(true);
    setError(null);
    try {
      const saved = await api.updateAgentDefinition(agent, { type: slug, scope: definition?.layer === "global" ? "global" : "project", workspace });
      setDefinition((current) => current ? { ...current, type: saved.type ?? slug, type_missing: false } : current);
      if (slug) {
        const loaded = await api.getAgentType(slug, workspace);
        setAssignedType(loaded);
      } else setAssignedType(null);
      setDraft(null);
      if (undoMessage) setToast({ message: undoMessage, undo: async () => { await assign(definition?.type ?? null); setToast(null); } });
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };

  const chooseType = (slug: string | null) => { void assign(slug); };

  const createBlank = async () => {
    setSaving(true);
    setError(null);
    try {
      const created = await api.createAgentType({ name: "New Agent Type", description: "", tools: ["*"], skills: [], section_order: [], enabled_sections: [], sections: [] });
      try {
        const saved = await api.updateAgentDefinition(agent, { type: created.slug, scope: definition?.layer === "global" ? "global" : "project", workspace });
        setDefinition((current) => current ? { ...current, type: saved.type ?? created.slug, type_missing: false } : current);
        setAssignedType(created);
        setVersions([{ version: created.version, updated_at: created.updated_at }]);
        setTypes((current) => [...current.filter((item) => item.slug !== created.slug), { ...created, agents: 1 }]);
        setToast({ message: `Created ${created.name}`, undo: async () => { await assign(definition?.type ?? null); setToast(null); } });
      } catch (reason) {
        setError(`Created ${created.name} (${created.slug}), but it remains unassigned: ${messageOf(reason)}`);
        setTypes((current) => [...current.filter((item) => item.slug !== created.slug), { ...created, agents: 0 }]);
      }
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  };

  const beginEdit = async () => {
    if (!assignedType) return;
    setError(null);
    try {
      await loadEditorCatalogs();
      setDraft(asDraft(assignedType));
    } catch (reason) {
      setError(messageOf(reason));
    }
  };

  const updateDraft = (change: Partial<Draft>) => setDraft((current) => current ? { ...current, ...change } : current);
  const updateSectionText = (section: AgentTypeSection, text: string) => {
    if (!draft) return;
    if (providerVariant === "all") {
      updateDraft({ sections: draft.sections.map((item) => item.id === section.id ? { ...item, text } : item) });
      return;
    }
    const variants = section.provider_variants.filter((item) => item.provider.trim().toLowerCase() !== providerVariant);
    if (text.length) variants.push({ provider: providerVariant, text });
    updateDraft({ sections: draft.sections.map((item) => item.id === section.id ? { ...item, provider_variants: variants } : item) });
  };

  const save = async (choice: SaveChoice) => {
    if (!draft || !assignedType) return;
    setSaving(true);
    setError(null);
    setConflict(false);
    try {
      if (choice === "copy") {
        const created = await api.createAgentType({ ...draft, copy_from: assignedType.slug });
        try {
          await api.updateAgentDefinition(agent, { type: created.slug, scope: definition?.layer === "global" ? "global" : "project", workspace });
          setDefinition((current) => current ? { ...current, type: created.slug, type_missing: false } : current);
          setAssignedType(created);
          setVersions([{ version: created.version, updated_at: created.updated_at }]);
          setDraft(null);
          setToast({ message: `Created ${created.name}`, undo: async () => { await assign(assignedType.slug); setToast(null); } });
        } catch (reason) {
          setError(`Created ${created.name} (${created.slug}), but it remains unassigned: ${messageOf(reason)}`);
          setTypes((current) => [...current.filter((item) => item.slug !== created.slug), { ...created, agents: 0 }]);
        }
      } else {
        const saved = await api.updateAgentType(assignedType.slug, { ...draft, base_version: assignedType.version });
        const previousVersion = assignedType.version;
        setAssignedType(saved);
        setVersions((current) => [{ version: saved.version, updated_at: saved.updated_at }, ...current]);
        setDraft(null);
        setTypes((current) => current.map((item) => item.slug === saved.slug ? { ...item, name: saved.name, description: saved.description, version: saved.version } : item));
        setToast({ message: `Applied To All ${types.find((item) => item.slug === saved.slug)?.agents ?? 0} Agents`, undo: async () => {
          try {
            const restored = await api.restoreAgentTypeVersion(saved.slug, previousVersion, { base_version: saved.version });
            setAssignedType(restored);
            setVersions((current) => [{ version: restored.version, updated_at: restored.updated_at }, ...current]);
            setToast(null);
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
    if (!assignedType) return;
    setLoading(true);
    setError(null);
    try {
      const current = await api.getAgentType(assignedType.slug, workspace);
      const history = await api.listAgentTypeVersions(assignedType.slug);
      setAssignedType(current);
      setVersions(history.versions);
      setDraft(asDraft(current));
      setConflict(false);
    } catch (reason) { setError(messageOf(reason)); }
    finally { setLoading(false); }
  };

  const restoreVersion = async (version: number) => {
    if (!assignedType) return;
    setError(null);
    try {
      const restored = await api.restoreAgentTypeVersion(assignedType.slug, version, { base_version: assignedType.version });
      setAssignedType(restored);
      setDraft(asDraft(restored));
      setVersions((current) => [{ version: restored.version, updated_at: restored.updated_at }, ...current]);
    } catch (reason) {
      if (isConflict(reason)) setConflict(true);
      else setError(messageOf(reason));
    }
  };

  if (loading) return <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} aria-hidden="true" /></div>;
  const count = assignedType ? types.find((item) => item.slug === assignedType.slug)?.agents ?? 0 : 0;
  const allTools = !!draft?.tools.includes("*");

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      {error ? <p role="alert" className="text-destructive text-sm break-words">{error}</p> : null}
      {conflict ? <div role="alert" className="flex flex-wrap items-center gap-3 text-sm"><span>This type changed elsewhere.</span><Button type="button" size="xs" variant="secondary" onClick={() => void reload()}>Reload Type</Button></div> : null}
      {definition?.type_missing ? <p role="status" className="text-sm">Type “{definition.type}” is missing. Choose an available type below.</p> : null}
      <section className="grid min-w-0 gap-2">
        <h2 className="text-sm font-semibold">Types</h2>
        <Button type="button" variant="ghost" size="sm" className={cn("justify-start", !definition?.type && "bg-white/[0.08]")} aria-pressed={!definition?.type} disabled={saving} onClick={() => chooseType(null)}>None</Button>
        {types.map((item) => <button key={item.slug} type="button" aria-pressed={definition?.type === item.slug} disabled={saving} onClick={() => chooseType(item.slug)} className={cn("flex flex-col items-start rounded-lg px-3 py-2 text-left", definition?.type === item.slug ? "bg-white/[0.1]" : "hover:bg-white/[0.04]")}>
          <span className="text-sm font-medium">{item.name}</span><span className="text-muted-foreground text-xs">{item.description}</span><span className="text-muted-foreground text-xs">{definition?.type === item.slug ? `Assigned To ${agent}` : `${item.agents} Agents`}</span>
        </button>)}
        <Button type="button" variant="ghost" size="sm" className="justify-start" disabled={saving} onClick={() => void createBlank()}>Create Agent Type</Button>
      </section>
      {assignedType && !draft ? <section className="flex flex-col gap-2 rounded-xl bg-white/[0.035] p-4">
        <h2 className="text-sm font-semibold">{assignedType.name}</h2><p className="text-muted-foreground text-sm">{assignedType.description}</p><p className="text-muted-foreground text-xs">{count} {count === 1 ? "Agent" : "Agents"}</p>
        <Button type="button" size="sm" className="w-fit" disabled={saving} onClick={() => void beginEdit()}>Edit Type</Button>
      </section> : null}
      {draft && assignedType ? <section className="grid gap-4 rounded-xl bg-white/[0.035] p-4">
        <div><h2 className="text-sm font-semibold">Edit Agent Type</h2><p className="text-muted-foreground mt-1 text-sm">Edit the role and shared settings for this agent type.</p><p className="text-muted-foreground mt-1 text-xs">Used By {count} {count === 1 ? "Agent" : "Agents"}</p></div>
        <label className="grid gap-1.5 text-sm font-medium">Type Name<Input aria-label="Type Name" value={draft.name} onChange={(event) => updateDraft({ name: event.target.value })} /></label>
        <label className="grid gap-1.5 text-sm font-medium">Description<textarea aria-label="Description" value={draft.description} onChange={(event) => updateDraft({ description: event.target.value })} rows={3} className="bg-muted/50 min-h-20 w-full resize-y rounded-lg px-3 py-2 text-sm font-normal leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" /></label>
        <section className="grid gap-3"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-semibold">System Prompt Sections</h3><div className="flex flex-wrap gap-1" role="group" aria-label="Prompt provider variant">{["all", ...providers].map((provider) => <Button key={provider} type="button" size="xs" variant="ghost" aria-pressed={providerVariant === provider} onClick={() => setProviderVariant(provider)}>{provider === "all" ? "All Providers" : provider}</Button>)}</div></div>{draft.sections.map((section, index) => <div key={section.id} className="grid gap-2 rounded-lg border border-white/10 p-3">
          <Input aria-label={`${section.id} title`} value={section.title} onChange={(event) => updateDraft({ sections: draft.sections.map((item) => item.id === section.id ? { ...item, title: event.target.value } : item) })} />
          <textarea aria-label={`Edit ${section.title}`} value={providerVariant === "all" ? section.text : section.provider_variants.find((item) => item.provider.trim().toLowerCase() === providerVariant)?.text ?? ""} onChange={(event) => updateSectionText(section, event.target.value)} rows={3} className="bg-muted/50 w-full resize-y rounded-lg px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring" />
          <div className="flex gap-2"><Button type="button" size="xs" variant="secondary" aria-pressed={draft.enabled_sections.includes(section.id)} onClick={() => updateDraft({ enabled_sections: draft.enabled_sections.includes(section.id) ? draft.enabled_sections.filter((id) => id !== section.id) : [...draft.enabled_sections, section.id] })}>{draft.enabled_sections.includes(section.id) ? "Remove" : "Add"} {section.title}</Button><Button type="button" size="xs" variant="ghost" disabled={index === 0} onClick={() => { const order = [...draft.section_order]; [order[index - 1], order[index]] = [order[index], order[index - 1]]; updateDraft({ section_order: order }); }}>Move Up</Button><Button type="button" size="xs" variant="ghost" disabled={index === draft.sections.length - 1} onClick={() => { const order = [...draft.section_order]; [order[index + 1], order[index]] = [order[index], order[index + 1]]; updateDraft({ section_order: order }); }}>Move Down</Button></div>
        </div>)}<Button type="button" size="sm" variant="secondary" className="w-fit" onClick={() => { let id = `section-${draft.sections.length + 1}`; while (draft.sections.some((item) => item.id === id)) id = `${id}-new`; const section: AgentTypeSection = { id, title: "New Section", text: "", provider_variants: [] }; updateDraft({ sections: [...draft.sections, section], section_order: [...draft.section_order, id], enabled_sections: [...draft.enabled_sections, id] }); }}>Add Section</Button></section>
        <section className="grid gap-3"><h3 className="text-sm font-semibold">Agent Type Defaults</h3><div><h4 className="mb-2 text-sm font-medium">Tools</h4><div className="mb-2 flex gap-1" role="group" aria-label="Tool Access">{(["All Tools", "Selected Tools"] as const).map((mode) => <Button key={mode} type="button" size="xs" variant="ghost" aria-pressed={(mode === "All Tools") === allTools} onClick={() => updateDraft({ tools: mode === "All Tools" ? ["*"] : (allTools ? tools.map(({ id }) => id) : draft.tools) })}>{mode}</Button>)}</div>{allTools ? <p className="text-muted-foreground px-2 py-2 text-sm">All available tools are enabled for this agent.</p> : <ChoiceList rows={tools} selected={new Set(draft.tools)} onToggle={(id) => updateDraft({ tools: draft.tools.includes(id) ? draft.tools.filter((item) => item !== id) : [...draft.tools, id] })} />}</div><div><h4 className="mb-2 text-sm font-medium">Skills</h4><ChoiceList rows={skills} selected={new Set(draft.skills)} onToggle={(id) => updateDraft({ skills: draft.skills.includes(id) ? draft.skills.filter((item) => item !== id) : [...draft.skills, id] })} /></div></section>
        <section className="grid gap-2"><div><h3 className="text-sm font-semibold">Version History</h3><p className="text-muted-foreground mt-1 text-xs">Restore a saved version to this editor.</p></div>{versions.map((item) => <div key={item.version} className="flex items-center justify-between rounded-lg bg-background/70 p-3"><span className="text-sm">Version {item.version}{item.version === assignedType.version ? " · Current" : ""}</span>{item.version !== assignedType.version ? <Button type="button" size="xs" variant="secondary" onClick={() => void restoreVersion(item.version)}>Restore</Button> : null}</div>)}</section>
        <div className="flex justify-end gap-2"><Button type="button" variant="ghost" onClick={() => setDraft(null)}>Cancel</Button><Button type="button" disabled={saving} onClick={() => setSaveOpen(true)}>Save Agent Type</Button></div>
      </section> : null}
      {toast ? <div role="status" className="bg-popover sticky bottom-1 flex items-center justify-center gap-3 rounded-xl px-4 py-2.5 text-sm shadow-lg"><span>{toast.message}</span><Button type="button" size="xs" variant="ghost" onClick={() => void toast.undo()}>Undo</Button></div> : null}
      <Dialog open={saveOpen} onOpenChange={setSaveOpen}><DialogContent className="rounded-3xl sm:max-w-[min(34rem,calc(100vw-2rem))]"><DialogHeader><DialogTitle>Save Agent Type Changes</DialogTitle><DialogDescription>Choose how these changes should be applied.</DialogDescription></DialogHeader><div className="grid gap-2">
        <button type="button" onClick={applyDraftToCopy} disabled={saving} className="rounded-xl bg-white/[0.035] p-3 text-left"><span className="block text-sm font-medium">Create A New Agent Type</span><span className="text-muted-foreground mt-1 block text-xs">Only {agent} changes. {assignedType?.name} stays as it is.</span></button>
        <button type="button" onClick={applyDraftToAll} disabled={saving} className="rounded-xl bg-white/[0.035] p-3 text-left"><span className="block text-sm font-medium">Apply To All {count} Agents</span><span className="text-muted-foreground mt-1 block text-xs">Updates the {assignedType?.name} type and all assigned agents.</span></button>
      </div><DialogFooter><Button type="button" variant="secondary" onClick={() => setSaveOpen(false)}>Cancel</Button></DialogFooter></DialogContent></Dialog>
    </div>
  );
}
