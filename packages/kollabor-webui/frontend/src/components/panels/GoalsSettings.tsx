import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import type { EngineApi, PanelField, Profile } from "@/api";

function Field({ id, label, help, aside, children }: { id: string; label: string; help?: string; aside?: ReactNode; children: ReactNode }) {
  return <div className="flex min-w-0 flex-col gap-1.5 py-2.5">
    <div className="flex min-w-0 items-center justify-between gap-3"><label htmlFor={id} className="min-w-0 text-sm font-medium break-words">{label}</label>{aside}</div>
    {children}{help ? <p className="text-muted-foreground max-w-prose text-xs break-words">{help}</p> : null}
  </div>;
}

type Values = Record<string, string | number | boolean>;
const keys = ["auto_turn_limit", "auto_time_limit_s", "token_budget", "reviewer_enabled", "reviewer_prompt", "reviewer_profile"];

export function GoalsSettings({ api, sessionId, profiles }: { api: EngineApi; sessionId: string; profiles: Profile[] }) {
  const [fields, setFields] = useState<Record<string, PanelField>>({});
  const [values, setValues] = useState<Values>({});
  const [dirty, setDirty] = useState<Values>({});
  const [target, setTarget] = useState("global");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    setMessage("");
    api.getPanel(sessionId, "config").then((panel) => {
      if (!active) return;
      if (panel.kind !== "form") throw new Error("Configuration is unavailable");
      const section = panel.sections.find((s) => s.title === "Goals");
      if (!section || keys.some((key) => !section.fields.some((f) => f.path === `goals.${key}`))) throw new Error("Goals settings are unavailable");
      const byKey = Object.fromEntries(section.fields.map((f) => [f.path.slice(6), f]));
      setFields(byKey);
      setValues(Object.fromEntries(keys.map((key) => [key, byKey[key].value ?? (key === "reviewer_enabled" ? true : key.startsWith("reviewer_") ? "" : 0)])) as Values);
    }).catch((error: unknown) => { if (active) setMessage(error instanceof Error ? error.message : String(error)); });
    return () => { active = false; };
  }, [api, sessionId]);
  const update = (key: string, value: string | number | boolean) => { setValues((v) => ({ ...v, [key]: value })); setDirty((v) => ({ ...v, [key]: value })); setMessage(""); };
  const editable = (key: string) => Boolean(fields[key]?.editable && !fields[key]?.managed_by);
  const save = async () => {
    setBusy(true); setMessage("");
    try {
      const changes = Object.fromEntries(Object.entries(dirty).map(([key, value]) => [`goals.${key}`, value]));
      const result = await api.panelAction(sessionId, "config", "save", { changes, target });
      if (!result.ok) { setMessage(result.message || "Could not save settings"); return; }
      setDirty({}); setMessage(result.message || "Settings saved");
    } catch (error) { setMessage(error instanceof Error ? error.message : String(error)); }
    finally { setBusy(false); }
  };
  if (!fields.reviewer_prompt) return <p role="status" className="p-4">{message || "Loading goals settings…"}</p>;
  return <div className="flex min-h-0 flex-1 flex-col"><div className="min-h-0 flex-1 overflow-y-auto px-4 pb-3 sm:px-6">
    <p className="text-muted-foreground pt-1 pb-1 text-xs">Limits apply to new goals; running goals keep theirs.</p>
    {([ ["auto_turn_limit", "Turn limit"], ["auto_time_limit_s", "Time limit (seconds)"], ["token_budget", "Token budget"] ] as const).map(([key, label]) => <Field key={key} id={key} label={label} help="Leave empty for Unlimited.">
      <Input id={key} type="number" inputMode="numeric" min={0} step={1} placeholder="Unlimited" value={Number(values[key]) === 0 ? "" : String(values[key])} disabled={!editable(key)} onChange={(e) => update(key, e.target.value === "" ? 0 : Number(e.target.value))} />
    </Field>)}
    <Field id="reviewer_enabled" label="Reviewer enabled" help="Review a reported completion."><input id="reviewer_enabled" type="checkbox" checked={Boolean(values.reviewer_enabled)} disabled={!editable("reviewer_enabled")} onChange={(e) => update("reviewer_enabled", e.target.checked)} /></Field>
    <Field id="reviewer_prompt" label="Goal reviewer prompt" help="Runs when the agent reports a goal complete. It sees the objective, transcript and cited evidence only." aside={<div className="flex shrink-0 items-center gap-2">{values.reviewer_prompt ? <Badge variant="outline">Modified</Badge> : <span className="text-muted-foreground text-xs">Default</span>}<Button type="button" variant="ghost" size="sm" disabled={!editable("reviewer_prompt") || !values.reviewer_prompt} onClick={() => update("reviewer_prompt", "")}>Reset to default</Button></div>}>
      <textarea id="reviewer_prompt" value={String(values.reviewer_prompt ?? "")} placeholder="Uses the bundled default prompt" disabled={!editable("reviewer_prompt")} onChange={(e) => update("reviewer_prompt", e.target.value)} spellCheck={false} rows={10} className="bg-background placeholder:text-muted-foreground min-h-40 w-full resize-y rounded-lg p-4 font-mono text-base leading-6 outline-none focus-visible:ring-2 focus-visible:ring-ring/50 md:text-xs md:leading-5" />
    </Field>
    <Field id="reviewer_profile" label="Goal reviewer profile" help="The profile the reviewer runs on."><select id="reviewer_profile" value={String(values.reviewer_profile ?? "")} disabled={!editable("reviewer_profile")} onChange={(e) => update("reviewer_profile", e.target.value)} className="bg-background w-full rounded-md border p-2 text-sm"><option value="">Same as the goal's profile</option>{values.reviewer_profile && !profiles.some((p) => p.name === values.reviewer_profile) ? <option value={String(values.reviewer_profile)}>{String(values.reviewer_profile)} (unavailable)</option> : null}{profiles.map((p) => <option key={p.name} value={p.name}>{p.name}{p.model ? ` · ${p.model}` : ""}</option>)}</select></Field>
    <div className="flex items-center gap-2 py-3"><label htmlFor="goal-target" className="text-sm">Save to</label><select id="goal-target" value={target} onChange={(e) => setTarget(e.target.value)}><option value="global">Global</option><option value="local">Local</option></select><Button onClick={save} disabled={busy || !Object.keys(dirty).length}>Save</Button></div>
    {message ? <p role="status" className="text-sm">{message}</p> : null}
  </div></div>;
}
