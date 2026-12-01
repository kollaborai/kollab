import { useState } from "react";
import type { ReactNode } from "react";
import { Blocks, BookOpen, Braces, FilePenLine, Image, Plug, RotateCcw, Search, Sparkles, Terminal, Undo2 } from "lucide-react";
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
import { cn } from "@/lib/utils";

export type AgentSettingsTab =
  | "session"
  | "system-prompt"
  | "agent-type"
  | "tools"
  | "skills"
  | "mcp-servers"
  | "plugins";

export const AGENT_SETTINGS_TABS: { id: AgentSettingsTab; label: string }[] = [
  { id: "session", label: "Session" },
  { id: "system-prompt", label: "System Prompt" },
  { id: "agent-type", label: "Agent Type" },
  { id: "tools", label: "Tools" },
  { id: "skills", label: "Skills" },
  { id: "mcp-servers", label: "MCP Servers" },
  { id: "plugins", label: "Plugins" },
];

type ChoiceRow = {
  id: string;
  title: string;
  detail: string;
  icon: typeof Terminal;
};

const TOOL_ROWS: ChoiceRow[] = [
  { id: "terminal", title: "Terminal", detail: "Run commands in the agent's workspace.", icon: Terminal },
  { id: "file-edit", title: "Read And Edit Files", detail: "Inspect files and make project changes.", icon: FilePenLine },
  { id: "web-search", title: "Web Search", detail: "Search for current documentation and references.", icon: Search },
  { id: "image-view", title: "View Images", detail: "Open images found in the workspace.", icon: Image },
];

const SKILL_ROWS: ChoiceRow[] = [
  { id: "code-review", title: "Code Review", detail: "Review changes for defects, scope, and maintainability.", icon: Braces },
  { id: "test-planning", title: "Test Planning", detail: "Choose focused checks and interpret their results.", icon: Search },
  { id: "git-workflow", title: "Git Workflow", detail: "Inspect branches, diffs, and commit history.", icon: Blocks },
  { id: "research", title: "Research", detail: "Gather evidence and summarize source material.", icon: BookOpen },
];

const MCP_ROWS: ChoiceRow[] = [
  { id: "github", title: "GitHub", detail: "Repository issues, pull requests, and code search.", icon: Blocks },
  { id: "filesystem", title: "Project Files", detail: "Read and update files within approved roots.", icon: FilePenLine },
  { id: "docs", title: "Documentation Search", detail: "Search the team's technical documentation.", icon: BookOpen },
];

const PLUGIN_ROWS: ChoiceRow[] = [
  { id: "context-compaction", title: "Context Compaction", detail: "Compact the conversation before the model window fills.", icon: Sparkles },
  { id: "workspace-notes", title: "Workspace Notes", detail: "Read and update the agent's shared project notes.", icon: BookOpen },
  { id: "issue-tracker", title: "Issue Tracker", detail: "Link work to the team's issue tracker.", icon: Plug },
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
      className="bg-muted/70 hover:bg-accent flex min-w-0 w-full items-center gap-3 rounded-2xl p-3 text-left transition-colors"
    >
      <span className={cn("grid size-9 shrink-0 place-items-center rounded-xl", selected ? "bg-highlight text-highlight-foreground" : "bg-muted text-muted-foreground")} aria-hidden="true">
        <row.icon className="size-4" />
      </span>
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
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 py-4 sm:px-6">
      {rows.map((row) => (
        <SelectableRow key={row.id} row={row} selected={selected.has(row.id)} onClick={() => onToggle(row.id)} />
      ))}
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
    <div className="bg-muted/70 flex min-w-0 items-start gap-3 rounded-2xl p-3">
      <button type="button" aria-pressed={selected} onClick={onToggle} className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-xl" aria-label={`${selected ? "Remove" : "Add"} ${title}`}>
        <span className={cn("grid size-9 place-items-center rounded-xl", selected ? "bg-highlight text-highlight-foreground" : "bg-muted text-muted-foreground")}><Sparkles className="size-4" /></span>
      </button>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium">{title}</h3>
          {!editing ? <Button type="button" variant="ghost" size="xs" onClick={onEdit}>Edit</Button> : null}
        </div>
        {editing ? (
          <div className="mt-2 grid gap-2">
            <textarea aria-label={`Edit ${title}`} value={editValue} onChange={(event) => onEditChange(event.target.value)} className="bg-background min-h-20 w-full resize-y rounded-lg p-2 text-xs leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" />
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

export function AgentSettings({
  tab,
  onTabChange,
  children,
  agentName,
}: {
  tab: AgentSettingsTab;
  onTabChange: (tab: AgentSettingsTab) => void;
  /** The real Session settings surface, supplied by PanelHost. */
  children?: ReactNode;
  agentName: string;
}) {
  const [includedSections, setIncludedSections] = useState(new Set(["boundaries", "review-style"]));
  const [sectionTexts, setSectionTexts] = useState<Record<string, string>>({});
  const [editingSection, setEditingSection] = useState<string | null>(null);
  const [sectionDraft, setSectionDraft] = useState("");
  const [providerVariant, setProviderVariant] = useState<"All Providers" | "Ollama">("All Providers");
  const [selectedType, setSelectedType] = useState("Review Agent");
  const [assignedType, setAssignedType] = useState("Review Agent");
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
  const agentsWithType = selectedType === "Review Agent" ? 3 : selectedType === "Default Agent" ? 5 : 2;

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
    const before = { name: typeName, description: typeDescription, version, selectedType, assignedType };
    if (saveTo === "new") {
      setTypeName(newTypeName.trim() || "Review Agent Copy");
      setTypeDescription(`${typeDescription} (copy)`);
      setSelectedType(newTypeName.trim() || "Review Agent Copy");
      setAssignedType(newTypeName.trim() || "Review Agent Copy");
      setVersion(1);
      showToast("New Agent Type Created", () => {
        setTypeName(before.name);
        setTypeDescription(before.description);
        setVersion(before.version);
        setSelectedType(before.selectedType);
        setAssignedType(before.assignedType);
      });
    } else {
      setVersion((value) => value + 1);
      showToast(`Applied To All ${agentsWithType} Agents`, () => setVersion(before.version));
    }
    setSaveOpen(false);
  };

  const openType = (name: string) => {
    setSelectedType(name);
    setTypeName(name);
    setTypeDescription(name === "Research Agent" ? "Finds evidence and summarizes technical research." : name === "Default Agent" ? "A general-purpose agent for this workspace." : "Reviews project changes and reports actionable findings.");
  };

  const promptSections = [
    { id: "boundaries", title: "Project Boundaries", detail: "Respect workspace rules and explain assumptions before taking broad actions.", usedBy: ["Review Agent", "Default Agent"] },
    { id: "review-style", title: "Review Style", detail: "Lead with actionable findings, sorted by impact, with file and line references.", usedBy: ["Review Agent"] },
    { id: "concise-output", title: "Concise Output", detail: providerVariant === "Ollama" ? "Keep responses compact for local models." : "Use short sections and avoid repeating the request.", usedBy: ["Research Agent", "Default Agent"] },
  ];

  const body = tab === "session" ? children : tab === "system-prompt" ? (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4 sm:px-6">
      <section className="bg-muted/50 rounded-2xl p-4">
        <div className="mb-3">
          <h2 className="text-base font-semibold">Role Prompt</h2>
          <p className="text-muted-foreground mt-1 text-sm">Instructions for {agentName}, included in {selectedType} prompts.</p>
        </div>
        <textarea
          aria-label="Role Prompt"
          defaultValue="Review the requested project changes. Find defects, gaps, and risks. Keep findings concrete and include file references."
          className="bg-background min-h-36 w-full resize-y rounded-2xl p-3 text-sm leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
      </section>
      <section className="flex min-w-0 flex-col gap-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold">Prompt Sections</h2>
            <p className="text-muted-foreground mt-1 text-sm">Reusable sections included in agent type prompts.</p>
          </div>
          <div className="bg-muted flex max-w-full flex-wrap rounded-lg p-1" role="group" aria-label="Prompt provider variant">
            {(["All Providers", "Ollama"] as const).map((variant) => (
              <Button key={variant} type="button" variant="ghost" size="sm" aria-pressed={providerVariant === variant} onClick={() => setProviderVariant(variant)} className={cn("h-7 px-3 text-xs", providerVariant === variant && "bg-background shadow-sm")}>{variant}</Button>
            ))}
          </div>
        </div>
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
      </section>
      <div className="bg-muted/50 flex flex-wrap items-center justify-between gap-2 rounded-2xl p-3">
        <span className="text-muted-foreground text-xs">Changes apply to This Agent.</span>
        <Button type="button" size="sm" onClick={() => showToast("System Prompt Saved")}>Save Changes</Button>
      </div>
      {toast ? <div role="status" className="bg-popover fixed bottom-4 left-1/2 z-[70] flex -translate-x-1/2 items-center gap-3 rounded-xl px-4 py-2.5 text-sm shadow-lg"><span>{toast.message}</span>{toast.undo ? <Button type="button" size="xs" variant="ghost" onClick={toast.undo}><Undo2 className="size-3.5" /> Undo</Button> : null}</div> : null}
    </div>
  ) : tab === "agent-type" ? (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4 sm:px-6">
      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(10rem,0.75fr)_minmax(0,2fr)]">
        <section className="bg-muted/50 flex flex-col gap-2 rounded-2xl p-3">
          <div className="px-1 pb-1">
            <h2 className="text-sm font-semibold">Agent Types</h2>
            <p className="text-muted-foreground mt-1 text-xs">3 shared types</p>
          </div>
          {["Review Agent", "Default Agent", "Research Agent"].map((name, index) => (
            <button key={name} type="button" aria-pressed={selectedType === name} onClick={() => openType(name)} className={cn("rounded-lg px-3 py-2.5 text-left", selectedType === name ? "bg-background text-highlight shadow-sm" : "hover:bg-background/70")}>
              <span className="block text-sm font-medium">{name}</span>
              <span className="text-muted-foreground mt-0.5 block text-xs">{assignedType === name ? `Assigned To ${agentName}` : `${index === 0 ? 3 : index === 1 ? 5 : 2} Agents`}</span>
            </button>
          ))}
          <Button type="button" variant="secondary" size="sm" className="mt-1" onClick={() => { setTypeName("New Agent Type"); setTypeDescription(""); setSelectedType("New Agent Type"); setVersion(1); }}>Create Agent Type</Button>
        </section>
        <section className="flex min-w-0 flex-col gap-3">
          <div className="bg-muted/50 flex min-w-0 flex-col gap-3 rounded-2xl p-4">
            <div>
              <h2 className="text-base font-semibold">Edit Agent Type</h2>
              <p className="text-muted-foreground mt-1 text-sm">Edit the role and shared settings for this agent type.</p>
            </div>
            <label className="grid gap-1.5 text-sm font-medium">Type Name<Input value={typeName} onChange={(event) => setTypeName(event.target.value)} /></label>
            <label className="grid gap-1.5 text-sm font-medium">Description<textarea value={typeDescription} onChange={(event) => setTypeDescription(event.target.value)} rows={3} className="bg-background min-h-20 w-full resize-y rounded-xl px-3 py-2 text-sm leading-relaxed outline-none focus-visible:ring-2 focus-visible:ring-ring" /></label>
            {selectedType !== assignedType ? <Button type="button" size="sm" variant="secondary" className="w-fit" onClick={() => { setAssignedType(selectedType); showToast(`Using ${selectedType} For ${agentName}`); }}>Use For {agentName}</Button> : null}
            <div className="mt-1 flex flex-wrap items-center justify-between gap-3">
              <span className="text-muted-foreground text-xs">Version {version} · Last Updated Today</span>
              <Button type="button" size="sm" onClick={() => setSaveOpen(true)}>Save Agent Type</Button>
            </div>
          </div>
          <div className="bg-muted/50 rounded-2xl p-4">
            <div className="mb-3 flex items-center justify-between gap-3">
              <div><h2 className="text-sm font-semibold">Version History</h2><p className="text-muted-foreground mt-1 text-xs">Restore a saved version to this editor.</p></div>
              <span className="text-muted-foreground text-xs">{version} versions</span>
            </div>
            {[version, Math.max(1, version - 1), Math.max(1, version - 2)].map((item, index) => (
              <div key={`${item}-${index}`} className="bg-background/70 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-2xl p-3 last:mb-0">
                <span><span className="block text-sm font-medium">Version {item}{index === 0 ? " · Current" : ""}</span><span className="text-muted-foreground mt-0.5 block text-xs">{index === 0 ? "Current draft" : index === 1 ? "Updated review checklist" : "Initial version"}</span></span>
                {index ? <Button type="button" size="xs" variant="secondary" onClick={() => { const previous = { name: typeName, description: typeDescription, version }; setTypeName(index === 1 ? selectedType : "Review Agent"); setTypeDescription(index === 1 ? "Updated review checklist and report structure." : "Reviews project changes and reports actionable findings."); setVersion(item); showToast(`Restored Version ${item}`, () => { setTypeName(previous.name); setTypeDescription(previous.description); setVersion(previous.version); }); }}><RotateCcw className="size-3" /> Restore</Button> : null}
              </div>
            ))}
          </div>
        </section>
      </div>
      {toast ? <div role="status" className="bg-popover fixed bottom-4 left-1/2 z-[70] flex -translate-x-1/2 items-center gap-3 rounded-xl px-4 py-2.5 text-sm shadow-lg"><span>{toast.message}</span>{toast.undo ? <Button type="button" size="xs" variant="ghost" onClick={toast.undo}><Undo2 className="size-3.5" /> Undo</Button> : null}</div> : null}
      <Dialog open={saveOpen} onOpenChange={setSaveOpen}>
        <DialogContent className="rounded-3xl sm:max-w-[min(34rem,calc(100vw-2rem))]">
          <DialogHeader>
            <DialogTitle>Save Agent Type Changes</DialogTitle>
            <DialogDescription>Choose how these changes should be applied.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <button type="button" aria-pressed={saveTo === "new"} onClick={() => setSaveTo("new")} className={cn("bg-muted/70 rounded-2xl p-3 text-left", saveTo === "new" && "ring-2 ring-highlight/50")}>
              <span className="block text-sm font-medium">Create A New Agent Type</span>
              <span className="text-muted-foreground mt-1 block text-xs">Only {agentName} changes. {selectedType} stays as it is.</span>
            </button>
            <button type="button" aria-pressed={saveTo === "all"} onClick={() => setSaveTo("all")} className={cn("bg-muted/70 rounded-2xl p-3 text-left", saveTo === "all" && "ring-2 ring-highlight/50")}>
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
      <div className="bg-sidebar/60 shrink-0 px-4 pt-4 sm:px-6">
        <p className="text-muted-foreground mb-2 text-sm">Choose which tools {agentName} can use in this workspace.</p>
        <div className="bg-muted mb-3 flex w-fit max-w-full flex-wrap rounded-xl p-1" role="group" aria-label="Tool Access">
          {(["All Tools", "Selected Tools"] as const).map((mode) => <Button key={mode} type="button" size="sm" variant="ghost" aria-pressed={toolMode === mode} onClick={() => setToolMode(mode)} className={cn("h-8 px-3 text-xs", toolMode === mode && "bg-background shadow-sm")}>{mode}</Button>)}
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
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="bg-sidebar/70 shrink-0 px-4 py-3 sm:px-6">
        <div role="tablist" aria-label="This Agent Settings" className="bg-muted flex max-w-full flex-wrap gap-1 rounded-xl p-1">
          {AGENT_SETTINGS_TABS.map((item) => (
            <Button key={item.id} type="button" role="tab" aria-selected={tab === item.id} variant="ghost" size="sm" onClick={() => onTabChange(item.id)} className={cn("h-8 px-3 text-xs", tab === item.id && "bg-background text-foreground shadow-sm")}>
              {item.label}
            </Button>
          ))}
        </div>
      </div>
      {body}
    </div>
  );
}
