import { useState } from "react";
import type { ReactNode } from "react";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { BookFilled, BriefcaseFilled, BrushFilled, Code1Filled, CodeFilled, ComponentFilled, DocumentSketchFilled, Edit2Filled, ElectricityFilled, Element3Filled, GalleryFilled, GlobalSearchFilled, LampChargeFilled, MagicStarFilled, NoteTextFilled, PlayCircleFilled, RotateLeftFilled, TaskSquareFilled, UndoFilled, UserTagFilled } from "@aliimam/icons";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn, onOffIcon } from "@/lib/utils";
import type { SettingsArea } from "@/proto/SettingsShell";

export type AgentSettingsTab =
  | "appearance"
  | "session"
  | "system-prompt"
  | "agent-type"
  | "tools"
  | "skills"
  | "mcp-servers"
  | "plugins";

export const AGENT_SETTINGS_TABS: SettingsArea<AgentSettingsTab>[] = [
  { id: "appearance", label: "Appearance", icon: BrushFilled },
  { id: "session", label: "Session", icon: PlayCircleFilled },
  { id: "system-prompt", label: "System Prompt", icon: NoteTextFilled },
  { id: "agent-type", label: "Agent Type", icon: UserTagFilled },
  { id: "tools", label: "Tools", icon: BriefcaseFilled },
  { id: "skills", label: "Skills", icon: LampChargeFilled },
  { id: "mcp-servers", label: "MCP Servers", icon: ElectricityFilled },
  { id: "plugins", label: "Plugins", icon: ComponentFilled },
];

const INITIAL_AGENT_TYPES = [
  { name: "Review Agent", description: "Reviews project changes and reports actionable findings.", agents: 3 },
  { name: "Default Agent", description: "A general-purpose agent for this workspace.", agents: 5 },
  { name: "Research Agent", description: "Finds evidence and summarizes technical research.", agents: 2 },
];

type ChoiceRow = {
  id: string;
  title: string;
  detail: string;
  icon: typeof Code1Filled;
};

const TOOL_ROWS: ChoiceRow[] = [
  { id: "terminal", title: "Terminal", detail: "Run commands in the agent's workspace.", icon: Code1Filled },
  { id: "file-edit", title: "Read and Edit Files", detail: "Inspect files and make project changes.", icon: DocumentSketchFilled },
  { id: "web-search", title: "Web Search", detail: "Search for current documentation and references.", icon: GlobalSearchFilled },
  { id: "image-view", title: "View Images", detail: "Open images found in the workspace.", icon: GalleryFilled },
];

const SKILL_ROWS: ChoiceRow[] = [
  { id: "code-review", title: "Code Review", detail: "Review changes for defects, scope, and maintainability.", icon: CodeFilled },
  { id: "test-planning", title: "Test Planning", detail: "Choose focused checks and interpret their results.", icon: TaskSquareFilled },
  { id: "git-workflow", title: "Git Workflow", detail: "Inspect branches, diffs, and commit history.", icon: Element3Filled },
  { id: "research", title: "Research", detail: "Gather evidence and summarize source material.", icon: BookFilled },
];

const MCP_ROWS: ChoiceRow[] = [
  { id: "github", title: "GitHub", detail: "Repository issues, pull requests, and code search.", icon: Element3Filled },
  { id: "filesystem", title: "Project Files", detail: "Read and update files within approved roots.", icon: DocumentSketchFilled },
  { id: "docs", title: "Documentation Search", detail: "Search the team's technical documentation.", icon: BookFilled },
];

const PLUGIN_ROWS: ChoiceRow[] = [
  { id: "context-compaction", title: "Context Compaction", detail: "Compact the conversation before the model window fills.", icon: MagicStarFilled },
  { id: "workspace-notes", title: "Workspace Notes", detail: "Read and update the agent's shared project notes.", icon: BookFilled },
  { id: "issue-tracker", title: "Issue Tracker", detail: "Link work to the team's issue tracker.", icon: ElectricityFilled },
];

function SelectableRow({
  row,
  selected,
  onClick,
}: {
  row: ChoiceRow;
  selected: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      className="hover:bg-white/[0.04] flex min-w-0 w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition-colors"
    >
      <row.icon aria-hidden="true" className={cn("size-8 shrink-0 transition-colors", onOffIcon(selected))} />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{row.title}</span>
        <span className="text-muted-foreground mt-0.5 block text-xs leading-relaxed">{row.detail}</span>
      </span>
    </button>
  );
}

function ChoiceList({
  rows,
  selected,
  onToggle,
}: {
  rows: ChoiceRow[];
  selected: Set<string>;
  onToggle: (id: string) => void;
}) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <div className="flex flex-col rounded-xl bg-white/[0.035] p-1">
        {rows.map((row) => (
          <SelectableRow key={row.id} row={row} selected={selected.has(row.id)} onClick={() => onToggle(row.id)} />
        ))}
      </div>
    </div>
  );
}

function SectionCard({
  title,
  detail,
  selected,
  usedBy,
  editing,
  editValue,
  onToggle,
  onTypeLink,
  onEdit,
  onEditChange,
  onSaveEdit,
  onCancelEdit,
}: {
  title: string;
  detail: string;
  selected: boolean;
  usedBy: string[];
  editing: boolean;
  editValue: string;
  onToggle: () => void;
  onTypeLink: (type: string) => void;
  onEdit: () => void;
  onEditChange: (value: string) => void;
  onSaveEdit: () => void;
  onCancelEdit: () => void;
}) {
  return (
    <div className="flex min-w-0 items-start gap-3 rounded-lg px-2.5 py-2.5 hover:bg-white/[0.04]">
      <button type="button" aria-pressed={selected} onClick={onToggle} className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-xl" aria-label={`${selected ? "Remove" : "Add"} ${title}`}>
        <MagicStarFilled aria-hidden="true" className={cn("size-9 transition-colors", onOffIcon(selected))} />
      </button>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium">{title}</h3>
          {!editing ? (
            <Button type="button" variant="ghost" size="icon-xs" aria-label={`Edit ${title}`} title="Edit" onClick={onEdit} className="text-muted-foreground hover:text-foreground">
              <Edit2Filled className="size-4" />
            </Button>
          ) : null}
        </div>
        {editing ? (
          <div className="mt-2 grid gap-2">
            <textarea aria-label={`Edit ${title}`} value={editValue} onChange={(event) => onEditChange(event.target.value)} className="bg-muted/50 min-h-20 w-full resize-y rounded-lg p-2 text-xs leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" size="xs" onClick={onCancelEdit}>Cancel</Button>
              <Button type="button" size="xs" onClick={onSaveEdit}>Save Section</Button>
            </div>
          </div>
        ) : <p className="text-muted-foreground mt-1 text-xs leading-relaxed">{detail}</p>}
        <div className="mt-2 flex flex-wrap items-center gap-1 text-xs">
          <span className="text-muted-foreground">Used By</span>
          {usedBy.map((type, index) => (
            <span key={type} className="inline-flex items-center gap-1">
              {index ? <span className="text-muted-foreground">·</span> : null}
              <button type="button" className="text-highlight hover:underline" onClick={() => onTypeLink(type)}>{type}</button>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

function AgentTypeEditor({
  appMode,
  agentName,
  selectedType,
  assignedType,
  agents,
  name,
  description,
  version,
  onNameChange,
  onDescriptionChange,
  onAssign,
  onSave,
}: {
  appMode: boolean;
  agentName: string;
  selectedType: string;
  assignedType: string;
  agents: number;
  name: string;
  description: string;
  version: number;
  onNameChange: (value: string) => void;
  onDescriptionChange: (value: string) => void;
  onAssign: () => void;
  onSave: () => void;
}) {
  return (
    <section className="flex min-w-0 flex-col gap-3">
      <div>
        <h2 className="text-sm font-semibold">Edit Agent Type</h2>
        <p className="text-muted-foreground mt-1 text-sm">Edit the role and shared settings for this agent type.</p>
        <p className="text-muted-foreground mt-1 text-sm">Used By {agents} Agents</p>
      </div>
      <label className="grid gap-1.5 text-sm font-medium">Type Name<Input value={name} onChange={(event) => onNameChange(event.target.value)} /></label>
      <label className="grid gap-1.5 text-sm font-medium">Description<textarea value={description} onChange={(event) => onDescriptionChange(event.target.value)} rows={3} className="bg-muted/50 min-h-20 w-full resize-y rounded-lg px-3 py-2 text-sm leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" /></label>
      {!appMode && selectedType !== assignedType ? <Button type="button" size="sm" variant="secondary" className="w-fit" onClick={onAssign}>Use For {agentName}</Button> : null}
      <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
        <span className="text-muted-foreground text-xs">Version {version} · Last Updated Today</span>
        <Button type="button" size="sm" onClick={onSave}>Save Agent Type</Button>
      </div>
    </section>
  );
}

export function AgentSettings({
  tab,
  onTabChange,
  children,
  agentName,
  appMode = false,
}: {
  tab: AgentSettingsTab;
  onTabChange: (tab: AgentSettingsTab) => void;
  /** The real Session settings surface, supplied by PanelHost. */
  children?: ReactNode;
  agentName: string;
  appMode?: boolean;
}) {
  const [includedSections, setIncludedSections] = useState(new Set(["boundaries", "review-style"]));
  const [sectionTexts, setSectionTexts] = useState<Record<string, string>>({});
  const [editingSection, setEditingSection] = useState<string | null>(null);
  const [sectionDraft, setSectionDraft] = useState("");
  const [providerVariant, setProviderVariant] = useState<"All Providers" | "Ollama">("All Providers");
  const [selectedType, setSelectedType] = useState("Review Agent");
  const [assignedType, setAssignedType] = useState("Review Agent");
  const [editingAppType, setEditingAppType] = useState(false);
  const [isNewType, setIsNewType] = useState(false);
  const [agentTypes, setAgentTypes] = useState(INITIAL_AGENT_TYPES);
  const [typeName, setTypeName] = useState("Review Agent");
  const [typeDescription, setTypeDescription] = useState("Reviews project changes and reports actionable findings.");
  const [version, setVersion] = useState(4);
  const [selectedTools, setSelectedTools] = useState(new Set(["terminal", "file-edit", "image-view"]));
  const [toolMode, setToolMode] = useState<"All Tools" | "Selected Tools">("Selected Tools");
  const [selectedSkills, setSelectedSkills] = useState(new Set(["code-review", "test-planning"]));
  const [selectedMcp, setSelectedMcp] = useState(new Set(["github", "filesystem"]));
  const [selectedPlugins, setSelectedPlugins] = useState(new Set(["context-compaction"]));
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveTo, setSaveTo] = useState<"new" | "all">("new");
  const [newTypeName, setNewTypeName] = useState("Review Agent Copy");
  const [toast, setToast] = useState<{ message: string; undo: (() => void) | null } | null>(null);
  const agentsWithType = agentTypes.find((type) => type.name === selectedType)?.agents ?? 0;

  const toggle = (setter: (next: Set<string>) => void, current: Set<string>, id: string) => {
    const next = new Set(current);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setter(next);
  };
  const toggleSection = (id: string) => toggle(setIncludedSections, includedSections, id);
  const toggleTool = (id: string) => toggle(setSelectedTools, selectedTools, id);
  const toggleSkill = (id: string) => toggle(setSelectedSkills, selectedSkills, id);
  const toggleMcp = (id: string) => toggle(setSelectedMcp, selectedMcp, id);
  const togglePlugin = (id: string) => toggle(setSelectedPlugins, selectedPlugins, id);

  const showToast = (message: string, undo: (() => void) | null = null) => {
    setToast({ message, undo });
    window.setTimeout(() => setToast((current) => current?.message === message ? null : current), 6000);
  };

  const commitType = () => {
    const before = { name: typeName, description: typeDescription, version, selectedType, assignedType, agentTypes };
    if (saveTo === "new") {
      const name = newTypeName.trim() || "Review Agent Copy";
      const description = `${typeDescription} (copy)`;
      setTypeName(name);
      setTypeDescription(description);
      setSelectedType(name);
      setAssignedType(name);
      setVersion(1);
      setAgentTypes((current) => current.some((type) => type.name === name) ? current : [...current, { name, description, agents: 1 }]);
      setIsNewType(false);
      showToast("New Agent Type Created", () => {
        setTypeName(before.name);
        setTypeDescription(before.description);
        setVersion(before.version);
        setSelectedType(before.selectedType);
        setAssignedType(before.assignedType);
        setAgentTypes(before.agentTypes);
      });
    } else {
      setVersion((value) => value + 1);
      setAgentTypes((current) => current.map((type) => type.name === selectedType ? { ...type, name: typeName, description: typeDescription } : type));
      setSelectedType(typeName);
      setAssignedType(typeName);
      showToast(`Applied To All ${agentsWithType} Agents`, () => {
        setTypeName(before.name);
        setTypeDescription(before.description);
        setVersion(before.version);
        setSelectedType(before.selectedType);
        setAssignedType(before.assignedType);
        setAgentTypes(before.agentTypes);
      });
    }
    setSaveOpen(false);
  };

  const openType = (name: string) => {
    setSelectedType(name);
    setTypeName(name);
    setTypeDescription(agentTypes.find((type) => type.name === name)?.description ?? "");
    setIsNewType(false);
  };

  const startNewType = () => {
    setTypeName("New Agent Type");
    setTypeDescription("");
    setSelectedType("New Agent Type");
    setVersion(1);
    setIsNewType(true);
    setEditingAppType(true);
  };

  const saveType = () => {
    if (!appMode) {
      setSaveOpen(true);
      return;
    }
    if (isNewType) {
      const name = typeName.trim() || "New Agent Type";
      const description = typeDescription.trim();
      setAgentTypes((current) => [...current.filter((type) => type.name !== name), { name, description, agents: 0 }]);
      setTypeName(name);
      setSelectedType(name);
      setIsNewType(false);
      setVersion(1);
      showToast("New Agent Type Created");
      setEditingAppType(false);
      return;
    }
    const before = { name: typeName, description: typeDescription, version };
    const savedName = typeName;
    const count = agentTypes.find((type) => type.name === selectedType)?.agents ?? 0;
    setAgentTypes((current) => current.map((type) => type.name === selectedType ? { ...type, name: typeName, description: typeDescription } : type));
    setSelectedType(typeName);
    setVersion((value) => value + 1);
    showToast(`Applied To All ${count} Agents`, () => {
      setTypeName(before.name);
      setTypeDescription(before.description);
      setVersion(before.version);
      setSelectedType(before.name);
      setAgentTypes((current) => current.map((type) => type.name === savedName ? { ...type, name: before.name, description: before.description } : type));
    });
  };

  const promptSections = [
    { id: "boundaries", title: "Project Boundaries", detail: "Respect workspace rules and explain assumptions before taking broad actions.", usedBy: ["Review Agent", "Default Agent"] },
    { id: "review-style", title: "Review Style", detail: "Lead with actionable findings, sorted by impact, with file and line references.", usedBy: ["Review Agent"] },
    { id: "concise-output", title: "Concise Output", detail: providerVariant === "Ollama" ? "Keep responses compact for local models." : "Use short sections and avoid repeating the request.", usedBy: ["Research Agent", "Default Agent"] },
  ];

  const body = appMode && !editingAppType ? (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-muted-foreground text-sm">Reusable defaults for agents in any project</p>
        <Button type="button" size="sm" onClick={startNewType}>New Agent Type</Button>
      </div>
      {agentTypes.map((type) => (
        <button key={type.name} type="button" onClick={() => { openType(type.name); setEditingAppType(true); }} className="bg-white/[0.035] hover:bg-white/[0.06] flex min-w-0 flex-col items-start gap-1 rounded-xl p-4 text-left">
          <span className="text-sm font-semibold">{type.name}</span>
          <span className="text-muted-foreground text-sm leading-relaxed">{type.description}</span>
          <span className="text-muted-foreground text-xs">{type.agents} Agents</span>
        </button>
      ))}
    </div>
  ) : tab === "session" ? children : tab === "system-prompt" ? (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <section>
        <div className="mb-3">
          <h2 className="text-sm font-semibold">Role Prompt</h2>
          <p className="text-muted-foreground mt-1 text-sm">Instructions for {agentName}, included in {selectedType} prompts.</p>
        </div>
        <textarea
          aria-label="Role Prompt"
          defaultValue="Review the requested project changes. Find defects, gaps, and risks. Keep findings concrete and include file references."
          className="bg-muted/50 min-h-36 w-full resize-y rounded-lg p-3 text-sm leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
      </section>
      <section className="flex min-w-0 flex-col gap-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold">Prompt Sections</h2>
            <p className="text-muted-foreground mt-1 text-sm">Reusable sections included in agent type prompts.</p>
          </div>
          <div className={segmentedTrack} role="group" aria-label="Prompt provider variant">
            {(["All Providers", "Ollama"] as const).map((variant) => (
              <Button key={variant} type="button" variant="ghost" size="sm" aria-pressed={providerVariant === variant} onClick={() => setProviderVariant(variant)} className={segmentedItem(providerVariant === variant)}>{variant}</Button>
            ))}
          </div>
        </div>
        <div className="flex flex-col rounded-xl bg-white/[0.035] p-1">
        {promptSections.map((section) => (
          <SectionCard
            key={section.id}
            title={section.title}
            detail={sectionTexts[section.id] ?? section.detail}
            usedBy={section.usedBy}
            selected={includedSections.has(section.id)}
            editing={editingSection === section.id}
            editValue={sectionDraft}
            onToggle={() => toggleSection(section.id)}
            onTypeLink={(type) => { openType(type); onTabChange("agent-type"); }}
            onEdit={() => { setEditingSection(section.id); setSectionDraft(sectionTexts[section.id] ?? section.detail); }}
            onEditChange={setSectionDraft}
            onSaveEdit={() => { setSectionTexts((current) => ({ ...current, [section.id]: sectionDraft })); setEditingSection(null); showToast(`${section.title} Saved`); }}
            onCancelEdit={() => setEditingSection(null)}
          />
        ))}
        </div>
      </section>
      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
        <span className="text-muted-foreground text-xs">Changes apply to This Agent.</span>
        <Button type="button" size="sm" onClick={() => showToast("System Prompt Saved")}>Save Changes</Button>
      </div>
      {toast ? <div role="status" className="bg-popover fixed bottom-4 left-1/2 z-[70] flex -translate-x-1/2 items-center gap-3 rounded-xl px-4 py-2.5 text-sm shadow-lg"><span>{toast.message}</span>{toast.undo ? <Button type="button" size="xs" variant="ghost" onClick={toast.undo}><UndoFilled className="size-3.5" /> Undo</Button> : null}</div> : null}
    </div>
  ) : tab === "agent-type" ? (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <div className="grid min-w-0 gap-6 lg:grid-cols-[minmax(10rem,13rem)_minmax(0,1fr)]">
        <section className="-ml-2.5 flex flex-col gap-px">
          <div className="px-2.5 pb-2">
            <h2 className="text-sm font-semibold">Types</h2>
          <p className="text-muted-foreground mt-1 text-xs">{agentTypes.length} shared types</p>
          </div>
          {agentTypes.map((type) => (
            <button key={type.name} type="button" data-testid="agent-type-choice" aria-pressed={selectedType === type.name} onClick={() => openType(type.name)} className={cn("rounded-lg px-2.5 py-2 text-left", selectedType === type.name ? "bg-white/[0.1]" : "hover:bg-white/[0.04]")}>
              <span className="block text-sm font-medium">{type.name}</span>
              <span className="text-muted-foreground mt-0.5 block text-xs">{assignedType === type.name ? `Assigned To ${agentName}` : `${type.agents} Agents`}</span>
            </button>
          ))}
          <Button type="button" variant="ghost" size="sm" className="text-muted-foreground hover:text-foreground mt-2 justify-start px-2.5" onClick={() => { setTypeName("New Agent Type"); setTypeDescription(""); setSelectedType("New Agent Type"); setVersion(1); setIsNewType(true); }}>Create Agent Type</Button>
        </section>
        <section className="flex min-w-0 flex-col gap-3">
          <AgentTypeEditor appMode={appMode} agentName={agentName} selectedType={selectedType} assignedType={assignedType}
            agents={agentsWithType} name={typeName} description={typeDescription} version={version}
            onNameChange={setTypeName} onDescriptionChange={setTypeDescription}
            onAssign={() => { setAssignedType(selectedType); showToast(`Using ${selectedType} For ${agentName}`); }} onSave={saveType} />
          <section className="grid gap-3 pt-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div><h2 className="text-sm font-semibold">System Prompt Sections</h2><p className="text-muted-foreground mt-1 text-xs">Shared sections included in this agent type.</p></div>
              <div className={segmentedTrack} role="group" aria-label="Prompt provider variant">
                {(["All Providers", "Ollama"] as const).map((variant) => <Button key={variant} type="button" variant="ghost" size="sm" aria-pressed={providerVariant === variant} onClick={() => setProviderVariant(variant)} className={segmentedItem(providerVariant === variant)}>{variant}</Button>)}
              </div>
            </div>
            <div className="flex flex-col rounded-xl bg-white/[0.035] p-1">{promptSections.map((section) => <SectionCard key={section.id} title={section.title} detail={sectionTexts[section.id] ?? section.detail} usedBy={section.usedBy} selected={includedSections.has(section.id)} editing={editingSection === section.id} editValue={sectionDraft} onToggle={() => toggleSection(section.id)} onTypeLink={(name) => { openType(name); if (appMode) setEditingAppType(true); else onTabChange("agent-type"); }} onEdit={() => { setEditingSection(section.id); setSectionDraft(sectionTexts[section.id] ?? section.detail); }} onEditChange={setSectionDraft} onSaveEdit={() => { setSectionTexts((current) => ({ ...current, [section.id]: sectionDraft })); setEditingSection(null); showToast(`${section.title} Saved`); }} onCancelEdit={() => setEditingSection(null)} />)}</div>
          </section>
          <section className="grid gap-4 pt-2">
            <h2 className="text-sm font-semibold">Agent Type Defaults</h2>
            {[
              { title: "Tools", rows: TOOL_ROWS, selected: selectedTools, toggle: toggleTool },
              { title: "Skills", rows: SKILL_ROWS, selected: selectedSkills, toggle: toggleSkill },
              { title: "MCP Servers", rows: MCP_ROWS, selected: selectedMcp, toggle: toggleMcp },
              { title: "Plugin Defaults", rows: PLUGIN_ROWS, selected: selectedPlugins, toggle: togglePlugin },
            ].map((group) => (
              <div key={group.title} className="grid min-w-0 gap-2">
                <h3 className="text-sm font-medium">{group.title}</h3>
                {group.rows.map((row) => <SelectableRow key={row.id} row={row} selected={group.selected.has(row.id)} onClick={() => group.toggle(row.id)} />)}
              </div>
            ))}
          </section>
          <div className="pt-2">
            <div className="mb-3 flex items-center justify-between gap-3">
              <div><h2 className="text-sm font-semibold">Version History</h2><p className="text-muted-foreground mt-1 text-xs">Restore a saved version to this editor.</p></div>
              <span className="text-muted-foreground text-xs">{version} versions</span>
            </div>
            {[version, Math.max(1, version - 1), Math.max(1, version - 2)].map((item, index) => (
              <div key={`${item}-${index}`} className="bg-background/70 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl p-3 last:mb-0">
                <span><span className="block text-sm font-medium">Version {item}{index === 0 ? " · Current" : ""}</span><span className="text-muted-foreground mt-0.5 block text-xs">{index === 0 ? "Current draft" : index === 1 ? "Updated review checklist" : "Initial version"}</span></span>
                {index ? <Button type="button" size="xs" variant="secondary" onClick={() => { const previous = { name: typeName, description: typeDescription, version }; setTypeName(index === 1 ? selectedType : "Review Agent"); setTypeDescription(index === 1 ? "Updated review checklist and report structure." : "Reviews project changes and reports actionable findings."); setVersion(item); showToast(`Restored Version ${item}`, () => { setTypeName(previous.name); setTypeDescription(previous.description); setVersion(previous.version); }); }}><RotateLeftFilled className="size-3" /> Restore</Button> : null}
              </div>
            ))}
          </div>
        </section>
      </div>
      {toast ? <div role="status" className="bg-popover fixed bottom-4 left-1/2 z-[70] flex -translate-x-1/2 items-center gap-3 rounded-xl px-4 py-2.5 text-sm shadow-lg"><span>{toast.message}</span>{toast.undo ? <Button type="button" size="xs" variant="ghost" onClick={toast.undo}><UndoFilled className="size-3.5" /> Undo</Button> : null}</div> : null}
      <Dialog open={saveOpen} onOpenChange={setSaveOpen}>
        <DialogContent className="rounded-3xl sm:max-w-[min(34rem,calc(100vw-2rem))]">
          <DialogHeader>
            <DialogTitle>Save Agent Type Changes</DialogTitle>
            <DialogDescription>Choose how these changes should be applied.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <button type="button" aria-pressed={saveTo === "new"} onClick={() => setSaveTo("new")} className={cn("bg-white/[0.035] rounded-xl p-3 text-left", saveTo === "new" && "ring-2 ring-highlight/50")}>
              <span className="block text-sm font-medium">Create A New Agent Type</span>
              <span className="text-muted-foreground mt-1 block text-xs">Only {agentName} changes. {selectedType} stays as it is.</span>
            </button>
            <button type="button" aria-pressed={saveTo === "all"} onClick={() => setSaveTo("all")} className={cn("bg-white/[0.035] rounded-xl p-3 text-left", saveTo === "all" && "ring-2 ring-highlight/50")}>
              <span className="block text-sm font-medium">Apply To All {agentsWithType} Agents</span>
              <span className="text-muted-foreground mt-1 block text-xs">Updates the {selectedType} type and all assigned agents.</span>
            </button>
            {saveTo === "new" ? <label className="grid gap-1.5 text-sm font-medium">New Type Name<Input value={newTypeName} onChange={(event) => setNewTypeName(event.target.value)} /></label> : null}
          </div>
          <DialogFooter>
            <Button type="button" variant="secondary" onClick={() => setSaveOpen(false)}>Cancel</Button>
            <Button type="button" onClick={commitType}>Save Changes</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  ) : tab === "tools" ? (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="shrink-0 px-4 pt-2 sm:px-6">
        <p className="text-muted-foreground mb-2 text-sm">Choose which tools {agentName} can use in this workspace.</p>
        <div className={cn(segmentedTrack, "mb-3")} role="group" aria-label="Tool Access">
          {(["All Tools", "Selected Tools"] as const).map((mode) => <Button key={mode} type="button" size="sm" variant="ghost" aria-pressed={toolMode === mode} onClick={() => setToolMode(mode)} className={segmentedItem(toolMode === mode)}>{mode}</Button>)}
        </div>
      </div>
      {toolMode === "Selected Tools" ? <ChoiceList rows={TOOL_ROWS} selected={selectedTools} onToggle={toggleTool} /> : <div className="text-muted-foreground flex-1 px-4 py-5 text-sm sm:px-6">All available tools are enabled for this agent.</div>}
    </div>
  ) : tab === "skills" ? (
    <ChoiceList rows={SKILL_ROWS} selected={selectedSkills} onToggle={toggleSkill} />
  ) : tab === "mcp-servers" ? (
    <ChoiceList rows={MCP_ROWS} selected={selectedMcp} onToggle={toggleMcp} />
  ) : (
    <ChoiceList rows={PLUGIN_ROWS} selected={selectedPlugins} onToggle={togglePlugin} />
  );

  return (
    <>{appMode && editingAppType ? <Button type="button" variant="ghost" size="sm" className="mx-4 mt-3 w-fit sm:mx-5" onClick={() => setEditingAppType(false)}>All Agent Types</Button> : null}{body}</>
  );
}
