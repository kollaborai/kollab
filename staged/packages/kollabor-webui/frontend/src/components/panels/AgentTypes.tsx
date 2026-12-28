import type { ReactNode } from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowCircleLeftFilled, ArrowDown1Filled, ArrowUp3Filled, BriefcaseFilled, Edit2Filled, LampChargeFilled, MagicStarFilled, RotateLeftFilled } from "@aliimam/icons";
import type { AgentType, AgentTypeEntry, AgentTypeSection, AgentSettingsApi } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { HoverHelp } from "@/components/ui/hover-help";
import { TooltipProvider } from "@/components/ui/tooltip";
import { cn, onOffIcon } from "@/lib/utils";
import { ChoiceList, type ChoiceRow } from "./ChoiceList";

type Version = { version: number; updated_at: string };
type Editable = Pick<AgentType, "name" | "description" | "section_order" | "enabled_sections" | "tools" | "skills" | "sections">;
type SectionEdit = { id: string; title: string; text: string; provider: string | null };
export type AgentTypeDraft = Editable;
const isConflict = (reason: unknown) => !!reason && typeof reason === "object" && "status" in reason && (reason as { status?: number }).status === 409;
const messageOf = (reason: unknown) => reason instanceof Error ? reason.message : String(reason);
const agentCount = (count: number) => `${count} Agent${count === 1 ? "" : "s"}`;
export const normalizeProvider = (provider: string) => provider.trim().toLowerCase();
const PROVIDER_NAMES: Record<string, string> = {
  acp: "ACP", anthropic: "Anthropic", azure_openai: "Azure OpenAI", custom: "Custom", gemini: "Gemini", ollama: "Ollama",
  openai: "OpenAI", openai_responses: "OpenAI Responses", openrouter: "OpenRouter",
};
/** A normalized provider id named as the design names it ("ollama" -> "Ollama"); unknown ids get a capital first letter. */
export const providerLabel = (provider: string) => PROVIDER_NAMES[provider] ?? provider.charAt(0).toUpperCase() + provider.slice(1);
export const agentTypeSectionRowClassName = "flex min-w-0 items-start gap-3 rounded-lg px-2.5 py-2.5 hover:bg-foreground/[0.04]";
export const agentTypeSectionToggleClassName = "grid size-9 shrink-0 place-items-center rounded-xl pointer-coarse:size-11";

function editable(type: AgentType): Editable {
  return {
    name: type.name, description: type.description, section_order: [...type.section_order],
    enabled_sections: [...type.enabled_sections], tools: [...type.tools], skills: [...type.skills],
    sections: type.sections.map((section) => ({ ...section, provider_variants: section.provider_variants.map((variant) => ({ ...variant })) })),
  };
}

export function AgentTypeFields({ draft, onChange, providers, tools, skills, beforeSections, onEdit, resetSectionEdit }: {
  draft: AgentTypeDraft;
  onChange: (change: Partial<AgentTypeDraft>) => void;
  providers: string[];
  tools: ChoiceRow[];
  skills: ChoiceRow[];
  beforeSections?: ReactNode;
  /** Called on every section title or text keystroke, so the parent can tell an edit happened. */
  onEdit?: () => void;
  /** A new value closes the open section edit (the parent replaced the draft). */
  resetSectionEdit?: number;
}) {
  const [sectionEdit, setSectionEdit] = useState<SectionEdit | null>(null);
  useEffect(() => { setSectionEdit(null); }, [resetSectionEdit]);
  const [providerVariant, setProviderVariant] = useState("all");
  const isAllTools = draft.tools.includes("*");
  const updateSection = (id: string, change: Partial<AgentTypeSection>) => onChange({ sections: draft.sections.map((section) => section.id === id ? { ...section, ...change } : section) });
  const moveSection = (id: string, offset: number) => {
    const from = draft.section_order.indexOf(id); const to = from + offset;
    if (to < 0 || to >= draft.section_order.length) return;
    const order = [...draft.section_order]; [order[from], order[to]] = [order[to], order[from]];
    onChange({ section_order: order });
  };
  const toggleSection = (id: string) => onChange({ enabled_sections: draft.enabled_sections.includes(id) ? draft.enabled_sections.filter((item) => item !== id) : draft.section_order.filter((item) => item === id || draft.enabled_sections.includes(item)) });
  const startSectionEdit = (section: AgentTypeSection) => {
    const provider = providerVariant === "all" ? null : providerVariant;
    const variant = provider ? section.provider_variants.find((item) => normalizeProvider(item.provider) === provider) : undefined;
    setSectionEdit({ id: section.id, title: section.title, text: provider ? variant?.text ?? "" : section.text, provider });
  };
  const saveSectionEdit = () => {
    if (!sectionEdit) return;
    const section = draft.sections.find((item) => item.id === sectionEdit.id);
    if (!section) { setSectionEdit(null); return; }
    if (!sectionEdit.provider) updateSection(sectionEdit.id, { title: sectionEdit.title, text: sectionEdit.text });
    else {
      const variants = section.provider_variants.filter((item) => normalizeProvider(item.provider) !== sectionEdit.provider);
      if (sectionEdit.text.length) variants.push({ provider: sectionEdit.provider, text: sectionEdit.text });
      updateSection(sectionEdit.id, { title: sectionEdit.title, provider_variants: variants });
    }
    setSectionEdit(null);
  };
  const addSection = () => {
    let suffix = draft.sections.length + 1;
    let id = `section-${suffix}`;
    while (draft.section_order.includes(id)) id = `section-${++suffix}`;
    const next: AgentTypeSection = { id, title: "New Section", text: "", provider_variants: [] };
    onChange({ sections: [...draft.sections, next], section_order: [...draft.section_order, id], enabled_sections: [...draft.enabled_sections, id] });
    setSectionEdit({ id, title: next.title, text: "", provider: providerVariant === "all" ? null : providerVariant });
  };
  const toggleValue = (field: "tools" | "skills", value: string) => {
    const current = draft[field];
    onChange({ [field]: current.includes(value) ? current.filter((item) => item !== value) : [...current.filter((item) => item !== "*"), value] });
  };
  const setToolMode = (mode: "all" | "selected") => onChange({ tools: mode === "all" ? ["*"] : (isAllTools ? tools.map(({ id }) => id) : draft.tools) });
  const orderedSections = draft.section_order.map((id) => draft.sections.find((section) => section.id === id)).filter((section): section is AgentTypeSection => !!section);
  const sectionProviders = [...new Set([...providers, ...draft.sections.flatMap((section) => section.provider_variants.map((variant) => normalizeProvider(variant.provider)).filter(Boolean))])].sort();
  return <TooltipProvider><>
    <label className="grid gap-1.5 text-sm font-medium">Type Name<Input aria-label="Type Name" value={draft.name} onChange={(event) => onChange({ name: event.target.value })} /></label>
    <label className="grid gap-1.5 text-sm font-medium">Description<textarea aria-label="Description" value={draft.description} onChange={(event) => onChange({ description: event.target.value })} rows={3} className="bg-muted/50 min-h-20 w-full resize-y rounded-lg px-3 py-2 text-sm font-normal leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" /></label>
    {beforeSections}
    <section className="grid gap-3 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><div><h2 className="text-sm font-semibold">System Prompt Sections</h2><p className="text-muted-foreground mt-1 text-xs">Shared sections included in this agent type.</p></div><div className="flex flex-wrap items-center gap-2"><span className="text-muted-foreground text-xs">Provider</span><div className={segmentedTrack} role="group" aria-label="Prompt provider variant">{["all", ...sectionProviders].map((provider) => <Button key={provider} type="button" variant="ghost" size="sm" aria-pressed={providerVariant === provider} onClick={() => setProviderVariant(provider)} className={segmentedItem(providerVariant === provider, "pointer-coarse:min-h-11 pointer-coarse:min-w-11")}>{provider === "all" ? "All Providers" : providerLabel(provider)}</Button>)}</div></div></div>
      {orderedSections.length ? <div className="flex flex-col rounded-xl bg-foreground/[0.035] p-1">{orderedSections.map((section, index) => {
        const enabled = draft.enabled_sections.includes(section.id); const editing = sectionEdit?.id === section.id;
        const displayedText = providerVariant === "all" ? section.text : section.provider_variants.find((variant) => normalizeProvider(variant.provider) === providerVariant)?.text ?? "";
        return <div key={section.id} className={agentTypeSectionRowClassName}>
          <HoverHelp className="mt-0.5" text={enabled ? "Remove this section from the agent type." : "Add this section to the agent type."}><button type="button" aria-pressed={enabled} aria-label={`${enabled ? "Remove" : "Add"} ${section.title}`} onClick={() => toggleSection(section.id)} className={agentTypeSectionToggleClassName}><MagicStarFilled aria-hidden="true" className={cn("size-9 transition-colors", onOffIcon(enabled))} /></button></HoverHelp>
          <div className="min-w-0 flex-1"><div className="flex flex-wrap items-center justify-between gap-2">{editing ? <Input aria-label={`${section.id} title`} value={sectionEdit.title} onChange={(event) => { onEdit?.(); setSectionEdit((current) => current ? { ...current, title: event.target.value } : current); }} className="min-w-0 flex-1 text-sm font-medium" /> : <h3 className="text-sm font-medium">{section.title}</h3>}
            <div className="flex items-center gap-1"><Button type="button" variant="ghost" size="icon-xs" aria-label={`Move ${section.title} up`} disabled={index === 0} onClick={() => moveSection(section.id, -1)} className="text-muted-foreground hover:text-foreground pointer-coarse:size-11"><ArrowUp3Filled className="size-4" /></Button><Button type="button" variant="ghost" size="icon-xs" aria-label={`Move ${section.title} down`} disabled={index === orderedSections.length - 1} onClick={() => moveSection(section.id, 1)} className="text-muted-foreground hover:text-foreground pointer-coarse:size-11"><ArrowDown1Filled className="size-4" /></Button>{!editing ? <Button type="button" variant="ghost" size="icon-xs" aria-label={`Edit ${section.title}`} title="Edit" onClick={() => startSectionEdit(section)} className="text-muted-foreground hover:text-foreground pointer-coarse:size-11"><Edit2Filled className="size-4" /></Button> : null}</div>
          </div>{editing ? <div className="mt-2 grid gap-2"><textarea aria-label={`Edit ${section.title}`} value={sectionEdit.text} onChange={(event) => { onEdit?.(); setSectionEdit((current) => current ? { ...current, text: event.target.value } : current); }} className="bg-muted/50 min-h-20 w-full resize-y rounded-lg p-2 text-xs font-normal leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" /><div className="flex justify-end gap-2"><Button type="button" variant="ghost" size="xs" onClick={() => setSectionEdit(null)}>Cancel</Button><Button type="button" size="xs" onClick={saveSectionEdit}>Save Section</Button></div></div> : <p className="text-muted-foreground mt-1 text-xs leading-relaxed">{displayedText}</p>}</div>
        </div>;
      })}</div> : null}
      <Button type="button" size="sm" variant="secondary" className="w-fit pointer-coarse:min-h-11 pointer-coarse:min-w-11" onClick={addSection}>Add Section</Button>
    </section>
    <section className="grid gap-4 pt-4"><h2 className="text-sm font-semibold">Agent Type Defaults</h2><div className="grid min-w-0 gap-2"><h3 className="text-sm font-medium">Tools</h3><div className={cn(segmentedTrack, "w-fit")} role="group" aria-label="Tool Access">{(["All Tools", "Selected Tools"] as const).map((mode) => <Button key={mode} type="button" size="sm" variant="ghost" aria-pressed={(mode === "All Tools") === isAllTools} onClick={() => setToolMode(mode === "All Tools" ? "all" : "selected")} className={segmentedItem((mode === "All Tools") === isAllTools, "pointer-coarse:min-h-11 pointer-coarse:min-w-11")}>{mode}</Button>)}</div>{!isAllTools ? <ChoiceList rows={tools} selected={new Set(draft.tools)} onToggle={(id) => toggleValue("tools", id)} /> : <div className="text-muted-foreground px-4 py-2 text-sm">All available tools are enabled for this agent.</div>}</div><div className="grid min-w-0 gap-2"><h3 className="text-sm font-medium">Skills</h3>{skills.length === 0 ? <div className="text-muted-foreground px-4 py-2 text-sm">No skills installed.</div> : <ChoiceList rows={skills} selected={new Set(draft.skills)} onToggle={(id) => toggleValue("skills", id)} />}</div></section>
  </></TooltipProvider>;
}

export function AgentTypes({ api, workspace = "", readOnly = false }: { api: AgentSettingsApi; workspace?: string; readOnly?: boolean }) {
  const [types, setTypes] = useState<AgentTypeEntry[]>([]);
  const [selected, setSelected] = useState<AgentType | null>(null);
  const [draft, setDraft] = useState<Editable | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [tools, setTools] = useState<ChoiceRow[]>([]);
  const [skills, setSkills] = useState<ChoiceRow[]>([]);
  const [profileProviders, setProfileProviders] = useState<string[]>([]);
  const [newType, setNewType] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const restoreInFlight = useRef(false);
  const editRevision = useRef(0);
  const [loadEpoch, setLoadEpoch] = useState(0);
  const [sectionReset, setSectionReset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [retrySlug, setRetrySlug] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);

  const loadList = useCallback(async () => {
    setLoading(true); setError(null); setRetrySlug(null);
    try { setTypes((await api.listAgentTypes(workspace)).types); }
    catch (reason) { setError(messageOf(reason)); }
    finally { setLoading(false); }
  }, [api, workspace]);
  useEffect(() => { void loadList(); }, [loadList]);

  const loadType = useCallback(async (slug: string) => {
    setLoading(true); setError(null); setConflict(false); setRetrySlug(slug);
    try {
      const [loaded, history, profileResult, catalog, library] = await Promise.all([
        api.getAgentType(slug, workspace), api.listAgentTypeVersions(slug),
        api.listProfiles(workspace),
        api.listTools(), api.listSkills(workspace),
      ]);
      setSelected(loaded); setDraft(editable(loaded)); setVersions(history.versions); setNewType(false); setLoadEpoch((n) => n + 1);
      setProfileProviders([...new Set(profileResult.profiles.map((profile) => profile.provider ? normalizeProvider(profile.provider) : "").filter(Boolean))]);
      setTools(catalog.tools.map((item) => ({ id: item.name, title: item.name, detail: item.description, icon: BriefcaseFilled })));
      setSkills(library.skills.map((item) => ({ id: item.name, title: item.name, detail: item.description, icon: LampChargeFilled })));
      setRetrySlug(null);
    } catch (reason) { setError(messageOf(reason)); }
    finally { setLoading(false); }
  }, [api, workspace]);

  const back = () => { editRevision.current += 1; setSelected(null); setDraft(null); setConflict(false); setError(null); setRetrySlug(null); setNewType(false); void loadList(); };
  const startNew = async () => {
    setSelected(null); setDraft(null); setNewType(true); setError(null); setRetrySlug(null); setConflict(false); setVersions([]); setProfileProviders([]); setTools([]); setSkills([]); setLoadEpoch((n) => n + 1); setLoading(true);
    try {
      const [result, catalog, library] = await Promise.all([
        api.listProfiles(workspace), api.listTools(), api.listSkills(workspace),
      ]);
      setProfileProviders([...new Set(result.profiles.map((profile) => profile.provider ? normalizeProvider(profile.provider) : "").filter(Boolean))]);
      setTools(catalog.tools.map((item) => ({ id: item.name, title: item.name, detail: item.description, icon: BriefcaseFilled })));
      setSkills(library.skills.map((item) => ({ id: item.name, title: item.name, detail: item.description, icon: LampChargeFilled })));
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setDraft({ name: "New Agent Type", description: "", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] });
      setLoading(false);
    }
  };
  const update = (change: Partial<Editable>) => {
    editRevision.current += 1;
    setDraft((current) => current ? { ...current, ...change } : current);
  };

  const save = async () => {
    if (!draft) return;
    const revisionAtStart = editRevision.current;
    setSaving(true); setError(null); setConflict(false);
    try {
      if (newType) {
        const created = await api.createAgentType({ name: draft.name, description: draft.description, section_order: draft.section_order, enabled_sections: draft.enabled_sections, tools: draft.tools, skills: draft.skills, sections: draft.sections });
        setSelected(created); setNewType(false);
        if (editRevision.current === revisionAtStart) {
          editRevision.current += 1; setDraft(editable(created)); setSectionReset((n) => n + 1);
        }
        await loadList();
        setVersions((await api.listAgentTypeVersions(created.slug)).versions);
        return;
      }
      if (!selected) return;
      const saved = await api.updateAgentType(selected.slug, { ...draft, base_version: selected.version });
      setSelected(saved);
      if (editRevision.current === revisionAtStart) {
        editRevision.current += 1; setDraft(editable(saved)); setSectionReset((n) => n + 1);
      }
      setVersions((current) => [{ version: saved.version, updated_at: saved.updated_at }, ...current]);
      await loadList();
    } catch (reason) {
      if (isConflict(reason)) setConflict(true);
      else setError(messageOf(reason));
    } finally { setSaving(false); }
  };

  const restore = async (version: number) => {
    if (!selected || restoreInFlight.current) return;
    const revisionAtStart = editRevision.current;
    restoreInFlight.current = true;
    setRestoring(true);
    setError(null); setConflict(false);
    try {
      const restored = await api.restoreAgentTypeVersion(selected.slug, version, { base_version: selected.version });
      setSelected(restored);
      if (editRevision.current === revisionAtStart) {
        setDraft(editable(restored));
        setSectionReset((n) => n + 1);
      }
      setVersions([{ version: restored.version, updated_at: restored.updated_at }, ...versions]);
      await loadList();
    } catch (reason) {
      if (isConflict(reason)) setConflict(true);
      else setError(messageOf(reason));
    } finally {
      restoreInFlight.current = false;
      setRestoring(false);
    }
  };

  const reload = () => selected ? void loadType(selected.slug) : void loadList();
  if (loading && !draft) return <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} aria-hidden="true" /></div>;
  if (!draft) return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-muted-foreground text-sm">Reusable defaults for agents in any project</p>
        <Button type="button" size="sm" disabled={readOnly} onClick={startNew}>New Agent Type</Button>
      </div>
      {error ? (
        <div className="flex flex-col items-start gap-3">
          <p role="alert" className="text-destructive text-sm break-words">{error}</p>
          <Button type="button" size="sm" variant="outline" onClick={() => retrySlug ? void loadType(retrySlug) : void loadList()}>
            Try Again
          </Button>
        </div>
      ) : null}
      {loading ? <div className="flex justify-center py-6"><MetaballLoader size={16} aria-hidden="true" /></div> : types.length ? types.map((item) => (
        <button key={item.slug} type="button" onClick={() => void loadType(item.slug)} className="bg-foreground/[0.035] hover:bg-foreground/[0.06] flex min-w-0 flex-col items-start gap-1 rounded-xl p-4 text-left">
          <span className="text-sm font-semibold">{item.name}</span>
          <span className="text-muted-foreground text-sm leading-relaxed">{item.description}</span>
          <span className="text-muted-foreground text-xs">{agentCount(item.agents)}</span>
        </button>
      )) : error ? null : <p className="text-muted-foreground py-5 text-sm">No Agent Types yet.</p>}
    </div>
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <Button type="button" variant="ghost" size="sm" className="-ml-2 mb-3 w-fit" disabled={restoring} onClick={back}><ArrowCircleLeftFilled className="size-4" />All Agent Types</Button>
      {error ? <p role="alert" className="text-destructive mb-3 text-sm break-words">{error}</p> : null}
      {conflict ? <div role="alert" className="mb-3 flex flex-wrap items-center gap-3 text-sm"><span>This type changed elsewhere.</span><Button type="button" size="xs" variant="secondary" onClick={reload}>Reload Type</Button></div> : null}
      <section className="flex min-w-0 flex-col gap-3">
        <div>
          <h2 className="text-sm font-semibold">Edit Agent Type</h2>
          <p className="text-muted-foreground mt-1 text-sm">Edit the role and shared settings for this agent type.</p>
          {!newType ? <p className="text-muted-foreground mt-1 text-sm">Used By {agentCount(types.find((item) => item.slug === selected?.slug)?.agents ?? 0)}</p> : null}
        </div>
        <AgentTypeFields key={`${newType ? "new" : selected?.slug}#${loadEpoch}`} draft={draft} onChange={update} onEdit={() => { editRevision.current += 1; }} resetSectionEdit={sectionReset} providers={profileProviders} tools={tools} skills={skills} beforeSections={<div className="mt-1 flex flex-wrap items-center justify-between gap-3">
          {!newType ? <span className="text-muted-foreground text-xs">Version {selected?.version}</span> : <span />}
          <Button type="button" size="sm" disabled={saving || restoring || readOnly} onClick={() => void save()}>{saving ? "Saving…" : "Save Agent Type"}</Button>
        </div>} />
      </section>
      {!newType ? <section className="pt-4"><div className="mb-3 flex items-center justify-between gap-3"><div><h2 className="text-sm font-semibold">Version History</h2><p className="text-muted-foreground mt-1 text-xs">Restore a saved version to this editor.</p></div><span className="text-muted-foreground text-xs">{versions.length} version{versions.length === 1 ? "" : "s"}</span></div>
        {versions.map((item) => <div key={item.version} className="bg-background/70 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl p-3 last:mb-0"><span className="text-sm font-medium">Version {item.version}{item.version === selected?.version ? " · Current" : ""}</span>{item.version !== selected?.version ? <Button type="button" size="xs" variant="secondary" disabled={restoring || readOnly} onClick={() => void restore(item.version)}><RotateLeftFilled className="size-3" /> Restore</Button> : null}</div>)}
      </section> : null}
    </div>
  );
}
