import { useCallback, useEffect, useRef, useState } from "react";
import type { EngineApi, McpElicitationRequest } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

type RecordValue = Record<string, unknown>;
type Action = "accept" | "decline" | "cancel";

function record(value: unknown): RecordValue | null {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as RecordValue : null;
}

function choices(field: RecordValue): { value: string; label: string }[] {
  if (Array.isArray(field.enum)) {
    const names = Array.isArray(field.enumNames) ? field.enumNames : [];
    return field.enum.flatMap((value, index) => typeof value === "string"
      ? [{ value, label: typeof names[index] === "string" ? names[index] as string : value }] : []);
  }
  const alternatives = Array.isArray(field.oneOf) ? field.oneOf : Array.isArray(field.anyOf) ? field.anyOf : [];
  return alternatives.flatMap((option) => {
    const item = record(option);
    return item && typeof item.const === "string"
      ? [{ value: item.const, label: typeof item.title === "string" ? item.title : item.const }] : [];
  });
}

function safeUrl(value: unknown): { url: string; host: string; suspicious: boolean } | null {
  if (typeof value !== "string" || !value || value.length > 8192 || /[\\\s\p{Cc}\p{Cf}\p{Cs}]/u.test(value)) return null;
  const authority = value.match(/^https?:\/\/([^/?#]*)/i)?.[1];
  if (!authority || authority.includes("@")) return null;
  try {
    const parsed = new URL(value);
    const local = parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1" || parsed.hostname === "[::1]";
    if (parsed.username || parsed.password || (parsed.protocol !== "https:" && !(parsed.protocol === "http:" && local))) return null;
    return { url: value, host: parsed.host, suspicious: parsed.hostname.toLowerCase().includes("xn--") };
  } catch { return null; }
}

function InteractionCard({ api, sessionId, request, onDone }: {
  api: EngineApi; sessionId: string; request: McpElicitationRequest; onDone: (id: string) => void;
}) {
  const schema = record(request.schema);
  const properties = record(schema?.properties);
  const required = Array.isArray(schema?.required) ? schema.required.filter((item): item is string => typeof item === "string") : [];
  const [values, setValues] = useState<RecordValue>(() => Object.fromEntries(
    Object.entries(properties ?? {}).flatMap(([name, value]) => {
      const field = record(value);
      if (!field) return [];
      if (field.default !== undefined) return [[name, field.default]];
      if (required.includes(name) && field.type === "string" && !choices(field).length) return [[name, ""]];
      if (required.includes(name) && field.type === "array") return [[name, []]];
      return [];
    }),
  ));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [opened, setOpened] = useState(false);
  const link = request.mode === "url" ? safeUrl(request.url) : null;

  async function answer(action: Action) {
    if (busy) return;
    if (action === "accept" && request.mode === "form") {
      if (!properties) { setError("This request has an unsupported form."); return; }
      for (const [name, value] of Object.entries(properties)) {
        const field = record(value);
        const chosen = values[name];
        if (field?.type === "array" && Array.isArray(chosen)) {
          if ((typeof field.minItems === "number" && chosen.length < field.minItems)
              || (typeof field.maxItems === "number" && chosen.length > field.maxItems)) {
            setError("Check the selected options and try again."); return;
          }
        }
        if (required.includes(name) && chosen === undefined) {
          setError("Complete the required fields and try again."); return;
        }
      }
    }
    setBusy(true); setError("");
    try {
      const content = action === "accept" && request.mode === "form" ? values : null;
      await api.respondMcpElicitation(sessionId, request.server, request.id, action, content);
      onDone(request.id);
    } catch { setError("Could not send this response. Check the values or try again."); }
    finally { setBusy(false); }
  }

  return <section className="m-3 max-h-[60vh] space-y-3 overflow-y-auto rounded-lg border bg-background p-4 text-sm" aria-label="MCP server request" aria-live="polite">
    <p className="font-semibold break-words">{request.server} requests information</p>
    <p className="whitespace-pre-wrap break-words">{request.message}</p>
    {request.mode === "form" ? <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void answer("accept"); }}>
      <p className="text-muted-foreground">Review your response. Never enter passwords, API keys, or payment details here.</p>
      {properties ? Object.entries(properties).map(([name, value]) => {
        const field = record(value);
        if (!field) return null;
        const label = typeof field.title === "string" ? field.title : name;
        const description = typeof field.description === "string" ? field.description : "";
        const isRequired = required.includes(name);
        const selected = values[name];
        const options = choices(field.type === "array" ? record(field.items) ?? {} : field);
        if (field.type === "array") {
          const selectedItems = Array.isArray(selected) ? selected.filter((item): item is string => typeof item === "string") : [];
          return <fieldset key={name} className="space-y-1"><legend>{label}{isRequired ? " (required)" : ""}</legend>
            {description ? <p className="text-muted-foreground whitespace-pre-wrap">{description}</p> : null}
            {options.map((option) => <label key={option.value} className="flex items-center gap-2"><input type="checkbox" checked={selectedItems.includes(option.value)} disabled={busy} onChange={(event) => setValues((previous) => ({ ...previous, [name]: event.target.checked ? [...selectedItems, option.value] : selectedItems.filter((item) => item !== option.value) }))} />{option.label}</label>)}
          </fieldset>;
        }
        if (field.type === "boolean" || options.length) {
          const selectOptions = field.type === "boolean"
            ? [{ value: true, label: "Yes" }, { value: false, label: "No" }]
            : options;
          const index = selectOptions.findIndex((option) => option.value === selected);
          const current = index < 0 ? "" : String(index + 1);
          return <label key={name} className="block space-y-1"><span>{label}{isRequired ? " (required)" : ""}</span>
            {description ? <span className="text-muted-foreground block whitespace-pre-wrap">{description}</span> : null}
            <select className="w-full rounded-md border bg-background p-2" value={current} required={isRequired} disabled={busy} onChange={(event) => {
              const next = Number(event.target.value) - 1;
              setValues((previous) => ({ ...previous, [name]: selectOptions[next]?.value }));
            }}><option value="">Choose…</option>{selectOptions.map((option, optionIndex) => <option key={optionIndex} value={String(optionIndex + 1)}>{option.label}</option>)}</select>
          </label>;
        }
        const numeric = field.type === "number" || field.type === "integer";
        const inputType = numeric ? "number" : field.format === "email" ? "email" : field.format === "date" ? "date" : "text";
        return <label key={name} className="block space-y-1"><span>{label}{isRequired ? " (required)" : ""}</span>
          {description ? <span className="text-muted-foreground block whitespace-pre-wrap">{description}</span> : null}
          {typeof field.pattern === "string" ? <span className="text-muted-foreground block break-all">Must match: {field.pattern}</span> : null}
          <Input type={inputType} value={typeof selected === "string" || typeof selected === "number" ? selected : ""} aria-required={isRequired} disabled={busy}
            minLength={typeof field.minLength === "number" ? field.minLength : undefined} maxLength={typeof field.maxLength === "number" ? field.maxLength : 8192}
            min={typeof field.minimum === "number" ? field.minimum : undefined} max={typeof field.maximum === "number" ? field.maximum : undefined}
            step={numeric ? field.type === "integer" ? 1 : "any" : undefined}
            onChange={(event) => { const next = event.target.value; setValues((previous) => ({ ...previous, [name]: numeric ? next === "" ? undefined : Number(next) : next })); }} />
        </label>;
      }) : <p role="alert">This request has an unsupported form.</p>}
      <Button type="submit" size="sm" disabled={busy || !properties}>Submit</Button>
    </form> : link ? <div className="space-y-2">
      <p>Review this address before opening it. Enter sensitive information only on a site you trust.</p>
      <p className="break-all font-semibold">{link.host}</p>
      <p className="break-all">{link.url}</p>
      {link.suspicious ? <p role="alert">This address uses an encoded domain. Check it carefully.</p> : null}
      <div className="flex flex-wrap gap-2"><Button type="button" size="sm" disabled={busy} onClick={() => { window.open(link.url, "_blank", "noopener,noreferrer"); setOpened(true); }}>Open Link</Button>
        <Button type="button" size="sm" variant="outline" disabled={busy || !opened} onClick={() => void answer("accept")}>Continue</Button></div>
    </div> : <p role="alert">This server supplied an invalid or unsafe address.</p>}
    {error ? <p role="alert" className="text-destructive">{error}</p> : null}
    <div className="flex flex-wrap gap-2"><Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void answer("decline")}>Decline</Button><Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void answer("cancel")}>Cancel</Button></div>
  </section>;
}

export function McpInteraction({ api, sessionId }: { api: EngineApi; sessionId: string }) {
  const [state, setState] = useState<{ sessionId: string; requests: McpElicitationRequest[] }>({ sessionId, requests: [] });
  const serial = useRef(0);
  const load = useCallback(async () => {
    const token = ++serial.current;
    try {
      const result = await api.listMcpElicitations(sessionId);
      if (token === serial.current && Array.isArray(result.requests)) setState({ sessionId, requests: result.requests });
    } catch { /* Older or offline agents do not expose interaction requests. */ }
  }, [api, sessionId]);
  useEffect(() => {
    setState({ sessionId, requests: [] });
    void load();
    const timer = window.setInterval(() => { if (document.visibilityState !== "hidden") void load(); }, 3000);
    const visibility = () => { if (document.visibilityState !== "hidden") void load(); };
    document.addEventListener("visibilitychange", visibility);
    return () => { serial.current += 1; window.clearInterval(timer); document.removeEventListener("visibilitychange", visibility); };
  }, [load, sessionId]);
  const request = state.sessionId === sessionId ? state.requests[0] : undefined;
  if (!request || typeof request.id !== "string" || typeof request.server !== "string" || typeof request.message !== "string") return null;
  return <InteractionCard key={request.id} api={api} sessionId={sessionId} request={request} onDone={(id) => {
    serial.current += 1;
    setState((previous) => previous.sessionId === sessionId
      ? { ...previous, requests: previous.requests.filter((item) => item.id !== id) } : previous);
    void load();
  }} />;
}
