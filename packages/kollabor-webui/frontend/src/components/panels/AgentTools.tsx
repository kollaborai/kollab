import { useCallback, useEffect, useRef, useState } from "react";
import { BriefcaseFilled } from "@aliimam/icons";
import type { AgentTool, EngineApi } from "@/api";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { Button } from "@/components/ui/button";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn, onOffIcon } from "@/lib/utils";
import { useAgentDefinitionSaveQueue } from "./useAgentDefinitionSaveQueue";

type ChoiceRow = { id: string; title: string; detail: string; icon: typeof BriefcaseFilled };

function SelectableRow({ row, selected, onClick }: { row: ChoiceRow; selected: boolean; onClick: () => void }) {
  return (
    <button type="button" aria-pressed={selected} onClick={onClick}
      className="hover:bg-white/[0.04] flex min-w-0 w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition-colors">
      <row.icon aria-hidden="true" className={cn("size-8 shrink-0 transition-colors", onOffIcon(selected))} />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{row.title}</span>
        <span className="text-muted-foreground mt-0.5 block text-xs leading-relaxed">{row.detail}</span>
      </span>
    </button>
  );
}

function ChoiceList({ rows, selected, onToggle }: { rows: ChoiceRow[]; selected: Set<string>; onToggle: (id: string) => void }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-2 pb-4 sm:px-6">
      <div className="flex flex-col rounded-xl bg-white/[0.035] p-1">
        {rows.map((row) => <SelectableRow key={row.id} row={row} selected={selected.has(row.id)} onClick={() => onToggle(row.id)} />)}
      </div>
    </div>
  );
}

function messageOf(error: unknown) {
  if (error && typeof error === "object" && "body" in error) {
    const body = (error as { body?: { detail?: unknown; error?: { detail?: unknown; message?: unknown } } }).body;
    const detail = body?.detail ?? body?.error?.detail ?? body?.error?.message;
    if (typeof detail === "string") return detail;
  }
  return error instanceof Error ? error.message : String(error);
}

export function AgentTools({ api, agent, workspace, displayName }: { api: EngineApi; agent: string; workspace: string; displayName: string }) {
  const [tools, setTools] = useState<AgentTool[]>([]);
  const [assigned, setAssigned] = useState<string[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const assignedRef = useRef<string[] | null>(null);
  const targetRef = useRef("");
  const generationRef = useRef(0);
  const target = `${agent}\u0000${workspace}`;

  const read = useCallback(async (agentName: string, folder: string, generation: number) => {
    try {
      const [catalog, definition] = await Promise.all([api.listTools(), api.getAgentDefinition(agentName, folder)]);
      if (generationRef.current !== generation) return;
      setTools(catalog.tools);
      assignedRef.current = definition.tools;
      setAssigned(definition.tools);
      setLoaded(true);
      setError(null);
    } catch (reason) {
      if (generationRef.current !== generation) return;
      setTools([]);
      assignedRef.current = [];
      setAssigned([]);
      setLoaded(false);
      setError(messageOf(reason));
    } finally {
      if (generationRef.current === generation) setLoading(false);
    }
  }, [api]);

  const saveDefinition = useAgentDefinitionSaveQueue({ api, agent, workspace, target, targetRef, generationRef, read, setError });

  useEffect(() => {
    const generation = ++generationRef.current;
    targetRef.current = target;
    assignedRef.current = null;
    setTools([]);
    setAssigned(null);
    setLoaded(false);
    setError(null);
    if (!agent || !workspace) { setLoading(false); return; }
    setLoading(true);
    void read(agent, workspace, generation);
    return () => { generationRef.current += 1; };
  }, [agent, workspace, target, read]);

  const allTools = assigned === null || assigned.includes("*");
  const rows: ChoiceRow[] = tools.map((tool) => ({
    id: tool.name,
    title: tool.name,
    detail: tool.description.split(/\r?\n/).map((line) => line.trim()).find(Boolean) ?? "",
    icon: BriefcaseFilled,
  }));
  const selected = new Set(assigned?.filter((name) => name !== "*") ?? []);

  const chooseMode = (mode: "All Tools" | "Selected Tools") => {
    if ((mode === "All Tools") === allTools) return;
    if (mode === "All Tools") {
      assignedRef.current = ["*"];
      setAssigned(["*"]);
      setError(null);
      saveDefinition("tools", ["*"]);
      return;
    }
    const next = allTools ? [...tools.map((tool) => tool.name), "mcp-tool"] : assigned ?? [];
    assignedRef.current = next;
    setAssigned(next);
    setError(null);
    saveDefinition("tools", next);
  };

  const toggle = (name: string) => {
    const next = new Set(assignedRef.current ?? []);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    const values = [...next];
    assignedRef.current = values;
    setAssigned(values);
    setError(null);
    saveDefinition("tools", values);
  };

  if (loading) return <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} aria-hidden="true" /></div>;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {error ? <p role="alert" className="text-destructive text-sm break-words px-4 pt-2 sm:px-6">{error}</p> : null}
      {loaded ? <>
        <div className="shrink-0 px-4 pt-2 sm:px-6">
          <p className="text-muted-foreground mb-2 text-sm">Choose which tools {displayName} can use in this workspace.</p>
          <div className={cn(segmentedTrack, "mb-3")} role="group" aria-label="Tool Access">
            {(["All Tools", "Selected Tools"] as const).map((mode) => <Button key={mode} type="button" size="sm" variant="ghost" aria-pressed={(mode === "All Tools") === allTools} onClick={() => chooseMode(mode)} className={segmentedItem((mode === "All Tools") === allTools)}>{mode}</Button>)}
          </div>
        </div>
        {allTools ? <div className="text-muted-foreground flex-1 px-4 py-5 text-sm sm:px-6">All available tools are enabled for this agent.</div>
          : rows.length ? <ChoiceList rows={rows} selected={selected} onToggle={toggle} />
            : <div className="text-muted-foreground flex-1 px-4 py-5 text-sm sm:px-6">No tools found.</div>}
      </> : null}
    </div>
  );
}
