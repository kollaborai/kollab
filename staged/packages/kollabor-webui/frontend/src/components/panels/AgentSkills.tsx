import { useCallback, useEffect, useRef, useState } from "react";
import { LampChargeFilled } from "@aliimam/icons";
import type { AgentSkill, AgentSettingsApi } from "@/api";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { ChoiceList, type ChoiceRow } from "./ChoiceList";
import { messageOf, useAgentDefinitionSaveQueue } from "./useAgentDefinitionSaveQueue";

export function AgentSkills({ api, agent, workspace, readOnly = false }: { api: AgentSettingsApi; agent: string; workspace: string; readOnly?: boolean }) {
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
    disabled: readOnly || skill.layer === "global" || skill.layer === "project",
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
