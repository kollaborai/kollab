import { useCallback, useEffect, useRef, useState } from "react";
import { LampChargeFilled } from "@aliimam/icons";
import type { AgentSkill, EngineApi } from "@/api";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { cn, onOffIcon } from "@/lib/utils";
import { messageOf, useAgentDefinitionSaveQueue } from "./useAgentDefinitionSaveQueue";

type ChoiceRow = {
  id: string;
  title: string;
  detail: string;
  icon: typeof LampChargeFilled;
  disabled?: boolean;
};

function SelectableRow({ row, selected, onClick }: { row: ChoiceRow; selected: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      disabled={row.disabled}
      onClick={onClick}
      className={cn(
        "hover:bg-white/[0.04] flex min-w-0 w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition-colors",
        row.disabled && "disabled:cursor-default disabled:hover:bg-transparent",
      )}
    >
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
        {rows.map((row) => (
          <SelectableRow key={row.id} row={row} selected={selected.has(row.id)} onClick={() => onToggle(row.id)} />
        ))}
      </div>
    </div>
  );
}

export function AgentSkills({ api, agent, workspace }: { api: EngineApi; agent: string; workspace: string }) {
  const [skills, setSkills] = useState<AgentSkill[]>([]);
  const [assigned, setAssigned] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const assignedRef = useRef<string[]>([]);
  const targetRef = useRef("");
  const generationRef = useRef(0);
  const target = `${agent}\u0000${workspace}`;

  const read = useCallback(async (agentName: string, folder: string, generation: number) => {
    try {
      const [library, definition] = await Promise.all([
        api.listSkills(folder),
        api.getAgentDefinition(agentName, folder),
      ]);
      if (generationRef.current !== generation) return;
      setSkills(library.skills);
      assignedRef.current = definition.skills ?? [];
      setAssigned(assignedRef.current);
      setError(null);
    } catch (reason) {
      if (generationRef.current !== generation) return;
      setSkills([]);
      assignedRef.current = [];
      setAssigned([]);
      setError(messageOf(reason));
    } finally {
      if (generationRef.current === generation) setLoading(false);
    }
  }, [api]);

  const saveDefinition = useAgentDefinitionSaveQueue({ api, agent, workspace, target, targetRef, generationRef, read, setError });

  useEffect(() => {
    const generation = ++generationRef.current;
    targetRef.current = target;
    assignedRef.current = [];
    setSkills([]);
    setAssigned([]);
    setError(null);
    if (!agent || !workspace) {
      setLoading(false);
      return;
    }
    setLoading(true);
    void read(agent, workspace, generation);
    return () => { generationRef.current += 1; };
  }, [agent, workspace, target, read]);

  const toggle = (name: string) => {
    const skill = skills.find((item) => item.name === name);
    if (!skill || skill.layer === "global" || skill.layer === "project") return;
    const previous = assignedRef.current;
    const isWildcard = previous.length === 1 && previous[0] === "*";
    const current = new Set(isWildcard ? skills.filter((item) => item.layer === "bundled").map((item) => item.name) : previous);
    if (isWildcard) current.delete(name);
    else if (current.has(name)) current.delete(name);
    else current.add(name);
    const next = [...current];
    assignedRef.current = next;
    setAssigned(next);
    setError(null);
    saveDefinition("skills", next);
  };

  if (loading) return <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} aria-hidden="true" /></div>;

  const rows: ChoiceRow[] = skills.map((skill) => ({
    id: skill.name,
    title: skill.name,
    detail: skill.description,
    icon: LampChargeFilled,
    disabled: skill.layer === "global" || skill.layer === "project",
  }));
  const selected = new Set(assigned.length === 1 && assigned[0] === "*"
    ? skills.filter((skill) => skill.layer === "bundled").map((skill) => skill.name)
    : assigned);
  for (const skill of skills) if (skill.layer === "global" || skill.layer === "project") selected.add(skill.name);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {error ? <p role="alert" className="text-destructive text-sm break-words px-4 pt-2 sm:px-6">{error}</p> : null}
      {rows.length ? <ChoiceList rows={rows} selected={selected} onToggle={toggle} /> : error ? null : <div className="text-muted-foreground flex-1 px-4 py-5 text-sm sm:px-6">No skills found.</div>}
    </div>
  );
}
