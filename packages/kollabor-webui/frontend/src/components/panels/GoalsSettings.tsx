import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { EngineApi, PanelField, Profile } from "@/api";
import { providerProfileLabel } from "@/components/panels/provider-profile-label";

function Field({ id, label, help, aside, children }: { id: string; label: string; help?: string; aside?: ReactNode; children: ReactNode }) {
  return <div className="flex min-w-0 flex-col gap-1.5 py-2.5">
    <div className="flex min-w-0 items-center justify-between gap-3"><label htmlFor={id} className="min-w-0 text-sm font-medium break-words">{label}</label>{aside}</div>
    {children}{help ? <p className="text-muted-foreground max-w-prose text-xs break-words">{help}</p> : null}
  </div>;
}

type Values = Record<string, string | number | boolean>;
// Radix Select has no empty-string item value; this stands for "" (the goal's own profile).
const SAME_PROFILE = "__same__";

/** "90m", "4h", "1h30m" or plain seconds -> seconds; "" -> 0 (Unlimited); null when unreadable. */
export function parseDuration(text: string): number | null {
  const t = text.trim().toLowerCase();
  if (!t) return 0;
  if (/^\d+$/.test(t)) return Number(t);
  const m = /^(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+)s)?$/.exec(t);
  if (!m || !(m[1] || m[2] || m[3])) return null;
  return Number(m[1] ?? 0) * 3600 + Number(m[2] ?? 0) * 60 + Number(m[3] ?? 0);
}

export function formatDuration(seconds: number): string {
  if (!seconds) return "";
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = seconds % 60;
  if (s) return String(seconds);
  return `${h ? `${h}h` : ""}${m ? `${m}m` : ""}`;
}
const keys = ["auto_turn_limit", "auto_time_limit_s", "token_budget", "reviewer_enabled", "reviewer_prompt", "reviewer_profile"];

export function GoalsSettings({ api, sessionId, profiles }: { api: EngineApi; sessionId: string; profiles: Profile[] }) {
  const [fields, setFields] = useState<Record<string, PanelField>>({});
  const [values, setValues] = useState<Values>({});
  const [dirty, setDirty] = useState<Values>({});
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [timeText, setTimeText] = useState<string | null>(null);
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
  const save = async (target: "global" | "local") => {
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
    <Field id="auto_turn_limit" label="Turn limit" help="Stop a goal after this many turns. Leave empty for Unlimited.">
      <Input id="auto_turn_limit" type="number" inputMode="numeric" min={0} step={1} placeholder="Unlimited" value={Number(values.auto_turn_limit) === 0 ? "" : String(values.auto_turn_limit)} disabled={!editable("auto_turn_limit")} onChange={(e) => update("auto_turn_limit", e.target.value === "" ? 0 : Number(e.target.value))} />
    </Field>
    <Field id="auto_time_limit_s" label="Time limit" help={timeText !== null && parseDuration(timeText) === null ? "Use a duration such as 90m or 4h." : "Stop a goal after this long, such as 90m or 4h. Leave empty for Unlimited."}>
      <Input id="auto_time_limit_s" type="text" placeholder="Unlimited" aria-invalid={timeText !== null && parseDuration(timeText) === null} value={timeText ?? formatDuration(Number(values.auto_time_limit_s) || 0)} disabled={!editable("auto_time_limit_s")} onChange={(e) => { setTimeText(e.target.value); const secs = parseDuration(e.target.value); if (secs !== null) update("auto_time_limit_s", secs); }} />
    </Field>
    <Field id="token_budget" label="Token budget" help="Stop a goal after this many tokens. Same as /goal --budget. Leave empty for Unlimited.">
      <Input id="token_budget" type="number" inputMode="numeric" min={0} step={1} placeholder="Unlimited" value={Number(values.token_budget) === 0 ? "" : String(values.token_budget)} disabled={!editable("token_budget")} onChange={(e) => update("token_budget", e.target.value === "" ? 0 : Number(e.target.value))} />
    </Field>
    <Field id="reviewer_enabled" label="Goal reviewer" help="Check a reported completion before the goal ends." aside={<label htmlFor="reviewer_enabled" className="pointer-coarse:flex pointer-coarse:size-11 pointer-coarse:items-center pointer-coarse:justify-center"><Switch id="reviewer_enabled" checked={Boolean(values.reviewer_enabled)} disabled={!editable("reviewer_enabled")} onCheckedChange={(on) => update("reviewer_enabled", on)} /></label>}>{null}</Field>
    <Field id="reviewer_prompt" label="Goal reviewer prompt" help="Runs when the agent reports a goal complete. It sees the objective, transcript and cited evidence only." aside={<div className="flex shrink-0 items-center gap-2">{values.reviewer_prompt ? <Badge variant="outline">Modified</Badge> : <span className="text-muted-foreground text-xs">Default</span>}<Button type="button" variant="ghost" size="sm" disabled={!editable("reviewer_prompt") || !values.reviewer_prompt} onClick={() => update("reviewer_prompt", "")}>Reset to default</Button></div>}>
      <textarea id="reviewer_prompt" value={String(values.reviewer_prompt ?? "")} placeholder="Uses the bundled default prompt" disabled={!editable("reviewer_prompt")} onChange={(e) => update("reviewer_prompt", e.target.value)} spellCheck={false} rows={10} className="bg-background placeholder:text-muted-foreground min-h-40 w-full resize-y rounded-lg p-4 font-mono text-base leading-6 outline-none focus-visible:ring-2 focus-visible:ring-ring/50 md:text-xs md:leading-5" />
    </Field>
    <Field id="reviewer_profile" label="Goal reviewer profile" help="The profile the reviewer runs on.">
      <Select value={String(values.reviewer_profile || SAME_PROFILE)} disabled={!editable("reviewer_profile")} onValueChange={(v) => update("reviewer_profile", v === SAME_PROFILE ? "" : v)}>
        <SelectTrigger id="reviewer_profile" className="w-full sm:w-auto"><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectItem value={SAME_PROFILE}>Same as the goal's profile</SelectItem>
          {values.reviewer_profile && !profiles.some((p) => p.name === values.reviewer_profile) ? <SelectItem value={String(values.reviewer_profile)}>{String(values.reviewer_profile)} (unavailable)</SelectItem> : null}
          {profiles.map((p) => <SelectItem key={p.name} value={p.name}>{providerProfileLabel(p.name)}{p.model ? ` · ${p.model}` : ""}</SelectItem>)}
        </SelectContent>
      </Select>
    </Field>
    <div className="flex flex-wrap items-center gap-2 py-3"><Button onClick={() => save("global")} disabled={busy || !Object.keys(dirty).length}>Save Globally</Button><Button variant="outline" onClick={() => save("local")} disabled={busy || !Object.keys(dirty).length}>Save to Project</Button></div>
    {message ? <p role="status" className="text-sm">{message}</p> : null}
  </div></div>;
}
