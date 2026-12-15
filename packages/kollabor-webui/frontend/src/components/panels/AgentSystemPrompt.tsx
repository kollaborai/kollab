import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Edit2Filled, MagicStarFilled } from "@aliimam/icons";
import type { AgentDefinition, AgentType, AgentTypeSection, AgentSettingsApi, EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { HoverHelp } from "@/components/ui/hover-help";
import { TooltipProvider } from "@/components/ui/tooltip";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn, onOffIcon } from "@/lib/utils";
import { useTimedToast } from "@/hooks/use-timed-toast";
import { useRoleBundles } from "@/hooks/use-role-bundles";
import { roleNameFromBundles } from "./panel-model";
import type { AgentSettingsTab } from "./AgentSettings";
import { agentTypeSectionRowClassName, agentTypeSectionToggleClassName, normalizeProvider, providerLabel } from "./AgentTypes";

type SectionEdit = { id: string; text: string; provider: string | null };
const messageOf = (reason: unknown) => reason instanceof Error ? reason.message : String(reason);
const isConflict = (reason: unknown) => !!reason && typeof reason === "object" && "status" in reason && (reason as { status?: number }).status === 409;
function completeType(type: AgentType) {
  return {
    name: type.name,
    description: type.description,
    section_order: [...type.section_order],
    enabled_sections: [...type.enabled_sections],
    tools: [...type.tools],
    skills: [...type.skills],
    sections: type.sections.map((section) => ({ ...section, provider_variants: section.provider_variants.map((variant) => ({ ...variant })) })),
  };
}

export function AgentSystemPrompt({ api, bundleApi, agent, workspace, onAgentTypeTab, readOnly = false, remote = false }: {
  api: AgentSettingsApi;
  bundleApi?: EngineApi;
  agent: string;
  workspace: string;
  readOnly?: boolean;
  remote?: boolean;
  onAgentTypeTab: (tab: AgentSettingsTab) => void;
}) {
  const bundles = useRoleBundles(bundleApi ?? (api as EngineApi), workspace, !remote);
  const [definition, setDefinition] = useState<AgentDefinition | null>(null);
  const [type, setType] = useState<AgentType | null>(null);
  const [rolePrompt, setRolePrompt] = useState("");
  const [selectedSections, setSelectedSections] = useState<string[]>([]);
  const [sectionsTouched, setSectionsTouched] = useState(false);
  const [provider, setProvider] = useState("all");
  const [edit, setEdit] = useState<SectionEdit | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [toast, setToast] = useTimedToast<string>();
  const loadRequest = useRef(0);

  const load = useCallback(async () => {
    const request = ++loadRequest.current;
    setLoading(true);
    setSaving(false);
    setError(null);
    setConflict(false);
    try {
      const current = await api.getAgentDefinition(agent, workspace);
      let loadedType: AgentType | null = null;
      if (current.type && !current.type_missing) loadedType = await api.getAgentType(current.type, workspace);
      if (request !== loadRequest.current) return;
      setDefinition(current);
      setType(loadedType);
      setRolePrompt(current.system_prompt);
      setSelectedSections(current.sections ?? loadedType?.enabled_sections ?? []);
      setSectionsTouched(false);
      setEdit(null);
    } catch (reason) {
      if (request === loadRequest.current) setError(messageOf(reason));
    } finally {
      if (request === loadRequest.current) setLoading(false);
    }
  }, [api, agent, workspace]);
  useEffect(() => {
    void load();
    return () => { loadRequest.current += 1; };
  }, [load]);

  const sectionProviders = useMemo(() => [...new Set((type?.sections ?? [])
    .flatMap((section) => section.provider_variants.map((variant) => normalizeProvider(variant.provider)))
    .filter(Boolean))].sort(), [type]);
  const orderedSections = useMemo(() => type
    ? type.section_order.map((id) => type.sections.find((section) => section.id === id)).filter((section): section is AgentTypeSection => !!section)
    : [], [type]);
  const selected = useMemo(() => new Set(selectedSections), [selectedSections]);
  const roleChanged = !!definition && rolePrompt !== definition.system_prompt;

  const toggleSection = (id: string) => {
    setSectionsTouched(true);
    setSelectedSections((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  };
  const save = async () => {
    if (!definition) return;
    const request = loadRequest.current;
    setSaving(true);
    setError(null);
    try {
      if (roleChanged) {
        const saved = await api.updateAgentPrompt(agent, {
          text: rolePrompt,
          scope: definition.layer === "global" ? "global" : "project",
          workspace,
        });
        if (request !== loadRequest.current) return;
        setDefinition((current) => current ? { ...current, system_prompt: saved.system_prompt } : current);
      }
      if (sectionsTouched && type) {
        const saved = await api.updateAgentDefinition(agent, {
          type: type.slug,
          sections: type.section_order.filter((id) => selected.has(id)),
          scope: definition.layer === "global" ? "global" : "project",
          workspace,
        });
        if (request !== loadRequest.current) return;
        setDefinition((current) => current ? { ...current, type: saved.type ?? type.slug, sections: type.section_order.filter((id) => selected.has(id)) } : current);
        setSectionsTouched(false);
      }
      if (request !== loadRequest.current) return;
      setToast("System Prompt Saved");
    } catch (reason) {
      if (request === loadRequest.current) setError(messageOf(reason));
    } finally {
      if (request === loadRequest.current) setSaving(false);
    }
  };

  const saveSection = async () => {
    if (!type || !edit) return;
    const request = loadRequest.current;
    const existing = type.sections.find((section) => section.id === edit.id);
    if (!existing) return;
    const sections = type.sections.map((section) => {
      if (section.id !== edit.id) return section;
      if (!edit.provider) return { ...section, text: edit.text };
      const variants = section.provider_variants.filter((item) => normalizeProvider(item.provider) !== edit.provider);
      if (edit.text.length) variants.push({ provider: edit.provider, text: edit.text });
      return { ...section, provider_variants: variants };
    });
    setSaving(true);
    setError(null);
    setConflict(false);
    try {
      const saved = await api.updateAgentType(type.slug, { ...completeType({ ...type, sections }), base_version: type.version });
      if (request !== loadRequest.current) return;
      setType(saved);
      setEdit(null);
      setToast(`${existing.title} Saved`);
    } catch (reason) {
      if (request === loadRequest.current) {
        if (isConflict(reason)) setConflict(true);
        else setError(messageOf(reason));
      }
    } finally {
      if (request === loadRequest.current) setSaving(false);
    }
  };

  if (loading) return <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} aria-hidden="true" /></div>;
  if (!definition) return <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">{error ? <p role="alert" className="text-destructive text-sm break-words">{error}</p> : null}</div>;
  const typed = !!type && !definition.type_missing;

  return (
    <TooltipProvider><div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      {error ? <p role="alert" className="text-destructive text-sm break-words">{error}</p> : null}
      {conflict ? <div role="alert" className="flex flex-wrap items-center gap-3 text-sm"><span>This type changed elsewhere.</span><Button type="button" size="xs" variant="secondary" onClick={() => void load()}>Reload Type</Button></div> : null}
      <section>
        <div className="mb-3">
          <h2 className="text-sm font-semibold">Role Prompt</h2>
          <p className="text-muted-foreground mt-1 text-sm">Instructions for {roleNameFromBundles(agent, bundles)}{typed ? `, included in ${type.name} prompts.` : "."}</p>
        </div>
        <textarea aria-label="Role Prompt" readOnly={readOnly} value={rolePrompt} onChange={(event) => setRolePrompt(event.target.value)} className="bg-muted/50 min-h-36 w-full resize-y rounded-lg p-3 text-sm leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" />
      </section>
      {typed ? <section className="flex min-w-0 flex-col gap-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div><h2 className="text-sm font-semibold">Prompt Sections</h2><p className="text-muted-foreground mt-1 text-sm">Reusable sections included in agent type prompts.</p></div>
          <div className="flex flex-wrap items-center gap-2"><span className="text-muted-foreground text-xs">Provider</span><div className={segmentedTrack} role="group" aria-label="Prompt provider variant">
            {["all", ...sectionProviders].map((item) => <Button key={item} type="button" variant="ghost" size="sm" aria-pressed={provider === item} onClick={() => setProvider(item)} className={segmentedItem(provider === item, "pointer-coarse:min-h-11 pointer-coarse:min-w-11")}>{item === "all" ? "All Providers" : providerLabel(item)}</Button>)}
          </div></div>
        </div>
        <div className="flex flex-col rounded-xl bg-foreground/[0.035] p-1">
          {orderedSections.map((section) => {
            const included = selected.has(section.id);
            const editing = edit?.id === section.id;
            const variant = provider === "all" ? undefined : section.provider_variants.find((item) => normalizeProvider(item.provider) === provider);
            const detail = variant?.text ?? section.text;
            return <div key={section.id} className={agentTypeSectionRowClassName}>
              <HoverHelp className="mt-0.5" text={included ? "Remove this section from this agent." : "Add this section to this agent."}><button type="button" disabled={readOnly} aria-pressed={included} aria-label={`${included ? "Remove" : "Add"} ${section.title}`} onClick={() => toggleSection(section.id)} className={agentTypeSectionToggleClassName}><MagicStarFilled aria-hidden="true" className={cn("size-9 transition-colors", onOffIcon(included))} /></button></HoverHelp>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-medium">{section.title}</h3>{!editing && !readOnly ? <Button type="button" variant="ghost" size="icon-xs" aria-label={`Edit ${section.title}`} title="Edit" onClick={() => setEdit({ id: section.id, text: detail, provider: provider === "all" ? null : provider })} className="text-muted-foreground hover:text-foreground pointer-coarse:size-11"><Edit2Filled className="size-4" /></Button> : null}</div>
                {editing ? <div className="mt-2 grid gap-2"><textarea aria-label={`Edit ${section.title}`} value={edit.text} onChange={(event) => setEdit((current) => current ? { ...current, text: event.target.value } : current)} className="bg-muted/50 min-h-20 w-full resize-y rounded-lg p-2 text-xs leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" /><div className="flex justify-end gap-2"><Button type="button" variant="ghost" size="xs" onClick={() => setEdit(null)}>Cancel</Button><Button type="button" size="xs" disabled={saving || readOnly} onClick={() => void saveSection()}>Save Section</Button></div></div> : <p className="text-muted-foreground mt-1 text-xs leading-relaxed">{detail}</p>}
                <div className="mt-2 flex flex-wrap items-center gap-1 text-xs"><span className="text-muted-foreground">Used By</span><button type="button" className="text-highlight hover:underline" onClick={() => onAgentTypeTab("agent-type")}>{type.name}</button></div>
              </div>
            </div>;
          })}
        </div>
      </section> : <p className="text-sm">No Agent Type. Choose one in <button type="button" className="text-highlight hover:underline" onClick={() => onAgentTypeTab("agent-type")}>Agent Type</button>.</p>}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-1"><span className="text-muted-foreground text-xs">Changes apply to this agent.</span><Button type="button" size="sm" disabled={saving || readOnly} onClick={() => void save()}>{saving ? "Saving…" : "Save Changes"}</Button></div>
      {toast ? <div role="status" className="bg-popover fixed bottom-4 left-1/2 z-[70] flex -translate-x-1/2 items-center gap-3 rounded-xl px-4 py-2.5 text-sm shadow-lg">{toast}</div> : null}
    </div></TooltipProvider>
  );
}
