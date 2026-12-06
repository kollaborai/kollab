import { useCallback, useEffect, useState } from "react";
import { ArrowCircleLeftFilled, BriefcaseFilled, LampChargeFilled, RotateLeftFilled } from "@aliimam/icons";
import type { AgentType, AgentTypeEntry, AgentTypeSection, EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn } from "@/lib/utils";
import { ChoiceList, type ChoiceRow } from "./ChoiceList";

type Version = { version: number; updated_at: string };
type Editable = Pick<AgentType, "name" | "description" | "section_order" | "enabled_sections" | "tools" | "skills" | "sections">;
const isConflict = (reason: unknown) => !!reason && typeof reason === "object" && "status" in reason && (reason as { status?: number }).status === 409;
const messageOf = (reason: unknown) => reason instanceof Error ? reason.message : String(reason);

function editable(type: AgentType): Editable {
  return {
    name: type.name, description: type.description, section_order: [...type.section_order],
    enabled_sections: [...type.enabled_sections], tools: [...type.tools], skills: [...type.skills],
    sections: type.sections.map((section) => ({ ...section, provider_variants: section.provider_variants.map((variant) => ({ ...variant })) })),
  };
}

export function AgentTypes({ api, workspace = "" }: { api: EngineApi; workspace?: string }) {
  const [types, setTypes] = useState<AgentTypeEntry[]>([]);
  const [selected, setSelected] = useState<AgentType | null>(null);
  const [draft, setDraft] = useState<Editable | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [tools, setTools] = useState<ChoiceRow[]>([]);
  const [skills, setSkills] = useState<ChoiceRow[]>([]);
  const [newType, setNewType] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [sectionEditing, setSectionEditing] = useState<string | null>(null);
  const [providerVariant, setProviderVariant] = useState("all");

  const loadList = useCallback(async () => {
    setLoading(true); setError(null);
    try { setTypes((await api.listAgentTypes(workspace)).types); }
    catch (reason) { setError(messageOf(reason)); }
    finally { setLoading(false); }
  }, [api, workspace]);
  useEffect(() => { void loadList(); }, [loadList]);

  const loadType = useCallback(async (slug: string) => {
    setLoading(true); setError(null); setConflict(false);
    try {
      const [loaded, history] = await Promise.all([api.getAgentType(slug, workspace), api.listAgentTypeVersions(slug)]);
      setSelected(loaded); setDraft(editable(loaded)); setVersions(history.versions); setNewType(false); setSectionEditing(null);
      const [catalog, library] = await Promise.all([api.listTools(), api.listSkills(workspace)]);
      setTools(catalog.tools.map((item) => ({ id: item.name, title: item.name, detail: item.description, icon: BriefcaseFilled })));
      setSkills(library.skills.map((item) => ({ id: item.name, title: item.name, detail: item.description, icon: LampChargeFilled })));
    } catch (reason) { setError(messageOf(reason)); }
    finally { setLoading(false); }
  }, [api, workspace]);

  const back = () => { setSelected(null); setDraft(null); setConflict(false); setError(null); setNewType(false); void loadList(); };
  const startNew = () => {
    setSelected(null); setNewType(true); setError(null); setConflict(false); setVersions([]);
    setDraft({ name: "New Agent Type", description: "", section_order: [], enabled_sections: [], tools: ["*"], skills: [], sections: [] });
  };
  const update = (change: Partial<Editable>) => setDraft((current) => current ? { ...current, ...change } : current);

  const save = async () => {
    if (!draft) return;
    setSaving(true); setError(null); setConflict(false);
    try {
      if (newType) {
        const created = await api.createAgentType({ name: draft.name, description: draft.description, section_order: draft.section_order, enabled_sections: draft.enabled_sections, tools: draft.tools, skills: draft.skills, sections: draft.sections });
        setSelected(created); setDraft(editable(created)); setNewType(false);
        await loadList();
        return;
      }
      if (!selected) return;
      const saved = await api.updateAgentType(selected.slug, { ...draft, base_version: selected.version });
      setSelected(saved); setDraft(editable(saved)); setVersions((current) => [{ version: saved.version, updated_at: saved.updated_at }, ...current]);
      await loadList();
    } catch (reason) {
      if (isConflict(reason)) setConflict(true);
      else setError(messageOf(reason));
    } finally { setSaving(false); }
  };

  const restore = async (version: number) => {
    if (!selected) return;
    setError(null); setConflict(false);
    try {
      const restored = await api.restoreAgentTypeVersion(selected.slug, version, { base_version: selected.version });
      setSelected(restored); setDraft(editable(restored)); setVersions([{ version: restored.version, updated_at: restored.updated_at }, ...versions]);
      await loadList();
    } catch (reason) {
      if (isConflict(reason)) setConflict(true);
      else setError(messageOf(reason));
    }
  };

  const reload = () => selected ? void loadType(selected.slug) : void loadList();
  const addSection = () => {
    if (!draft) return;
    let suffix = draft.sections.length + 1;
    let id = `section-${suffix}`;
    while (draft.section_order.includes(id)) id = `section-${++suffix}`;
    const next: AgentTypeSection = { id, title: "New Section", text: "", provider_variants: [] };
    update({ sections: [...draft.sections, next], section_order: [...draft.section_order, id], enabled_sections: [...draft.enabled_sections, id] });
    setSectionEditing(id);
  };
  const patchSection = (id: string, change: Partial<AgentTypeSection>) => update({ sections: draft!.sections.map((section) => section.id === id ? { ...section, ...change } : section) });
  const moveSection = (id: string, offset: number) => {
    if (!draft) return;
    const from = draft.section_order.indexOf(id); const to = from + offset;
    if (to < 0 || to >= draft.section_order.length) return;
    const order = [...draft.section_order]; [order[from], order[to]] = [order[to], order[from]];
    update({ section_order: order });
  };
  const toggleSection = (id: string) => {
    if (!draft) return;
    update({ enabled_sections: draft.enabled_sections.includes(id) ? draft.enabled_sections.filter((item) => item !== id) : draft.section_order.filter((item) => item === id || draft.enabled_sections.includes(item)) });
  };
  const toggleValue = (field: "tools" | "skills", value: string) => {
    if (!draft) return;
    const current = draft[field];
    update({ [field]: current.includes(value) ? current.filter((item) => item !== value) : [...current.filter((item) => item !== "*"), value] });
  };
  const setToolMode = (mode: "all" | "selected") => {
    if (!draft) return;
    if (mode === "all") update({ tools: ["*"] });
    else update({ tools: draft.tools.includes("*") ? tools.map(({ id }) => id) : draft.tools });
  };

  if (loading && !draft) return <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} aria-hidden="true" /></div>;
  if (!draft) return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-muted-foreground text-sm">Reusable defaults for agents in any project</p>
        <Button type="button" size="sm" onClick={startNew}>New Agent Type</Button>
      </div>
      {error ? <p role="alert" className="text-destructive text-sm break-words">{error}</p> : null}
      {loading ? <div className="flex justify-center py-6"><MetaballLoader size={16} aria-hidden="true" /></div> : types.length ? types.map((item) => (
        <button key={item.slug} type="button" onClick={() => void loadType(item.slug)} className="bg-white/[0.035] hover:bg-white/[0.06] flex min-w-0 flex-col items-start gap-1 rounded-xl p-4 text-left">
          <span className="text-sm font-semibold">{item.name}</span>
          <span className="text-muted-foreground text-sm leading-relaxed">{item.description}</span>
          <span className="text-muted-foreground text-xs">{item.agents} Agents</span>
        </button>
      )) : error ? null : <p className="text-muted-foreground py-5 text-sm">No Agent Types yet.</p>}
    </div>
  );

  const isAllTools = draft.tools.includes("*");
  const orderedSections = draft.section_order.map((id) => draft.sections.find((section) => section.id === id)).filter((section): section is AgentTypeSection => !!section);
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <Button type="button" variant="ghost" size="sm" className="-ml-2 mb-3 w-fit" onClick={back}><ArrowCircleLeftFilled className="size-4" />All Agent Types</Button>
      {error ? <p role="alert" className="text-destructive mb-3 text-sm break-words">{error}</p> : null}
      {conflict ? <div role="alert" className="mb-3 flex flex-wrap items-center gap-3 text-sm"><span>This type changed elsewhere.</span><Button type="button" size="xs" variant="secondary" onClick={reload}>Reload Type</Button></div> : null}
      <section className="flex min-w-0 flex-col gap-3">
        <div>
          <h2 className="text-sm font-semibold">Edit Agent Type</h2>
          <p className="text-muted-foreground mt-1 text-sm">Edit the role and shared settings for this agent type.</p>
          {!newType ? <p className="text-muted-foreground mt-1 text-sm">Used By {types.find((item) => item.slug === selected?.slug)?.agents ?? 0} Agents</p> : null}
        </div>
        <label className="grid gap-1.5 text-sm font-medium">Type Name<input aria-label="Type Name" value={draft.name} onChange={(event) => update({ name: event.target.value })} className="bg-muted/50 rounded-lg px-3 py-2 text-sm" /></label>
        <label className="grid gap-1.5 text-sm font-medium">Description<textarea aria-label="Description" value={draft.description} onChange={(event) => update({ description: event.target.value })} rows={3} className="bg-muted/50 min-h-20 w-full resize-y rounded-lg px-3 py-2 text-sm leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" /></label>
        <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
          {!newType ? <span className="text-muted-foreground text-xs">Version {selected?.version}</span> : <span />}
          <Button type="button" size="sm" disabled={saving} onClick={() => void save()}>{saving ? "Saving Agent Type" : "Save Agent Type"}</Button>
        </div>
      </section>
      <section className="grid gap-3 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2"><div><h2 className="text-sm font-semibold">System Prompt Sections</h2><p className="text-muted-foreground mt-1 text-xs">Shared sections included in this agent type.</p></div>
          <div className={segmentedTrack} role="group" aria-label="Prompt provider variant">{["all", "ollama"].map((provider) => <Button key={provider} type="button" variant="ghost" size="sm" aria-pressed={providerVariant === provider} onClick={() => setProviderVariant(provider)} className={segmentedItem(providerVariant === provider)}>{provider === "all" ? "All Providers" : "Ollama"}</Button>)}</div>
        </div>
        <div className="flex flex-col rounded-xl bg-white/[0.035] p-1">
          {orderedSections.map((section, index) => <div key={section.id} className="min-w-0 rounded-lg px-2.5 py-2.5 hover:bg-white/[0.04]">
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" aria-pressed={draft.enabled_sections.includes(section.id)} aria-label={`${draft.enabled_sections.includes(section.id) ? "Remove" : "Add"} ${section.title}`} onClick={() => toggleSection(section.id)} className="grid size-9 place-items-center rounded-xl">{draft.enabled_sections.includes(section.id) ? "✓" : "+"}</button>
              <input aria-label={`${section.id} title`} value={section.title} onChange={(event) => patchSection(section.id, { title: event.target.value })} className="bg-transparent min-w-0 flex-1 text-sm font-medium" />
              <Button type="button" size="xs" variant="ghost" disabled={index === 0} onClick={() => moveSection(section.id, -1)}>Move Up</Button>
              <Button type="button" size="xs" variant="ghost" disabled={index === orderedSections.length - 1} onClick={() => moveSection(section.id, 1)}>Move Down</Button>
              <Button type="button" size="xs" variant="ghost" onClick={() => setSectionEditing(sectionEditing === section.id ? null : section.id)}>Edit</Button>
            </div>
            {sectionEditing === section.id ? <div className="mt-2 grid gap-2"><textarea aria-label={`Edit ${section.title}`} value={providerVariant === "all" ? section.text : section.provider_variants.find((variant) => variant.provider === providerVariant)?.text ?? ""} onChange={(event) => {
              if (providerVariant === "all") patchSection(section.id, { text: event.target.value });
              else {
                const variants = [...section.provider_variants]; const position = variants.findIndex((item) => item.provider === providerVariant);
                if (position < 0) variants.push({ provider: providerVariant, text: event.target.value }); else variants[position] = { ...variants[position], text: event.target.value };
                patchSection(section.id, { provider_variants: variants });
              }
            }} className="bg-muted/50 min-h-20 w-full resize-y rounded-lg p-2 text-xs leading-relaxed" /><Button type="button" size="xs" className="justify-self-end" onClick={() => setSectionEditing(null)}>Save Section</Button></div> : <p className="text-muted-foreground mt-1 text-xs leading-relaxed">{section.text}</p>}
            <div className="mt-3 grid gap-2 border-t border-white/10 pt-2"><span className="text-xs font-medium">Provider Variants</span>{section.provider_variants.map((variant) => <div key={variant.provider} className="grid gap-1"><label className="text-xs">{variant.provider}<textarea aria-label={`${section.id} ${variant.provider} variant`} value={variant.text} onChange={(event) => patchSection(section.id, { provider_variants: section.provider_variants.map((item) => item.provider === variant.provider ? { ...item, text: event.target.value } : item) })} className="bg-muted/50 mt-1 min-h-16 w-full rounded-lg p-2" /></label></div>)}<Button type="button" size="xs" variant="secondary" className="w-fit" onClick={() => patchSection(section.id, { provider_variants: [...section.provider_variants, { provider: "ollama", text: "" }] })}>Add Provider Variant</Button></div>
          </div>)}
        </div>
        <Button type="button" size="sm" variant="secondary" className="w-fit" onClick={addSection}>Add Section</Button>
      </section>
      <section className="grid gap-4 pt-4">
        <h2 className="text-sm font-semibold">Agent Type Defaults</h2>
        <div className="grid min-w-0 gap-2"><h3 className="text-sm font-medium">Tools</h3><div className={cn(segmentedTrack, "w-fit")} role="group" aria-label="Tool Access">{(["All Tools", "Selected Tools"] as const).map((mode) => <Button key={mode} type="button" size="sm" variant="ghost" aria-pressed={(mode === "All Tools") === isAllTools} onClick={() => setToolMode(mode === "All Tools" ? "all" : "selected")} className={segmentedItem((mode === "All Tools") === isAllTools)}>{mode}</Button>)}</div>{!isAllTools ? <ChoiceList rows={tools} selected={new Set(draft.tools)} onToggle={(id) => toggleValue("tools", id)} /> : <div className="text-muted-foreground px-4 py-2 text-sm">All available tools are enabled for this agent.</div>}</div>
        <div className="grid min-w-0 gap-2"><h3 className="text-sm font-medium">Skills</h3><ChoiceList rows={skills} selected={new Set(draft.skills)} onToggle={(id) => toggleValue("skills", id)} /></div>
      </section>
      {!newType ? <section className="pt-4"><div className="mb-3 flex items-center justify-between gap-3"><div><h2 className="text-sm font-semibold">Version History</h2><p className="text-muted-foreground mt-1 text-xs">Restore a saved version to this editor.</p></div><span className="text-muted-foreground text-xs">{versions.length} versions</span></div>
        {versions.map((item) => <div key={item.version} className="bg-background/70 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl p-3 last:mb-0"><span className="text-sm font-medium">Version {item.version}{item.version === selected?.version ? " · Current" : ""}</span>{item.version !== selected?.version ? <Button type="button" size="xs" variant="secondary" onClick={() => void restore(item.version)}><RotateLeftFilled className="size-3" /> Restore</Button> : null}</div>)}
      </section> : null}
    </div>
  );
}
