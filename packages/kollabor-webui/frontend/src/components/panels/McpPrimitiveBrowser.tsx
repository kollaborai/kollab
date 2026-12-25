import { useEffect, useRef, useState } from "react";
import { type EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { insertIntoComposer } from "@/composer-insertion";

type Action = "list_resources" | "list_resource_templates" | "read_resource" | "list_prompts" | "get_prompt";
type Item = Record<string, unknown>;

function itemsFrom(value: unknown): Item[] {
  return Array.isArray(value) ? value.filter((item): item is Item => typeof item === "object" && item !== null && !Array.isArray(item)) : [];
}

function resultText(value: unknown): { label: string; text: string }[] {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return [];
  const record = value as Item;
  const resources = itemsFrom(record.contents).flatMap((item) => typeof item.text === "string"
    ? [{ label: typeof item.uri === "string" ? item.uri : "Resource", text: item.text }] : []);
  const messages = itemsFrom(record.messages).flatMap((item) => {
    const content = typeof item.content === "object" && item.content !== null && !Array.isArray(item.content) ? item.content as Item : {};
    return typeof content.text === "string" ? [{ label: typeof item.role === "string" ? item.role : "Message", text: content.text }] : [];
  });
  return [...resources, ...messages];
}

export function McpPrimitiveBrowser({ api, sessionId, device = "", server, capabilities, contentRevision = "" }: {
  api: EngineApi; sessionId: string; device?: string; server: string; capabilities: string[]; contentRevision?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [items, setItems] = useState<Item[] | null>(null);
  const [visibleCount, setVisibleCount] = useState(200);
  const [kind, setKind] = useState<"resources" | "templates" | "prompts">("resources");
  const [uri, setUri] = useState("");
  const [prompt, setPrompt] = useState<Item | null>(null);
  const [arguments_, setArguments] = useState<Record<string, string>>({});
  const [result, setResult] = useState<unknown>(null);
  const [draftNotice, setDraftNotice] = useState("");
  const [stale, setStale] = useState(false);
  const [resourceUnverified, setResourceUnverified] = useState(false);
  const serial = useRef(0);
  const revision = useRef(contentRevision);
  useEffect(() => () => { serial.current += 1; }, []);
  useEffect(() => {
    if (revision.current === contentRevision) return;
    revision.current = contentRevision;
    serial.current += 1;
    if (items !== null || result !== null || prompt !== null || busy) setStale(true);
    setBusy(false);
  }, [busy, contentRevision, items, prompt, result]);

  async function request(action: Action, inputs: Record<string, unknown> = {}) {
    const token = ++serial.current;
    setBusy(true); setError(""); setDraftNotice("");
    setResult(null); setResourceUnverified(false);
    if (action.startsWith("list_")) { setItems(null); setPrompt(null); }
    try {
      const response = await api.accessMcpPrimitive(sessionId, server, action, inputs);
      if (token !== serial.current) return;
      setStale(false);
      if (typeof response.error === "string") {
        setError(response.error.replace(/[\p{Cc}\p{Cf}\p{Cs}]/gu, " ").slice(0, 512));
        return;
      }
      if (action.startsWith("list_")) {
        if (!Array.isArray(response.items)) throw new Error("Invalid MCP list response");
        setItems(itemsFrom(response.items));
        setVisibleCount(200);
        setKind(action === "list_prompts" ? "prompts" : action === "list_resource_templates" ? "templates" : "resources");
        setPrompt(null); setArguments({}); setResult(null);
      } else if (action === "read_resource") {
        const { _kollab_resource_monitoring: monitoring, _kollab_content_changed: changed, ...content } = response;
        setResourceUnverified(monitoring !== true);
        setStale(changed === true);
        setResult(content);
      } else setResult(response);
    } catch {
      if (token === serial.current) setError("Could not load this MCP content. Check the connection and try again.");
    } finally {
      if (token === serial.current) setBusy(false);
    }
  }

  const promptName = typeof prompt?.name === "string" ? prompt.name : "";
  const promptArguments = itemsFrom(prompt?.arguments).filter((item) => typeof item.name === "string" && item.name.length > 0);
  const readable = resultText(result);
  function addToDraft() {
    const clean = (value: string) => value.replace(/[\p{Cc}\p{Cf}\p{Cs}]/gu, " ").slice(0, 256);
    const content = `MCP content from ${clean(server)}:\n\n${readable.map((item) => `${clean(item.label)}:\n${item.text}`).join("\n\n")}`;
    const status = insertIntoComposer(sessionId, device, content);
    setDraftNotice(status === "inserted" ? "Added to this agent's draft. Review it before sending."
      : status === "not-open" ? "Open this agent's chat to add content to its draft."
        : status === "too-large" ? "This content is too large for the draft. Copy a smaller selection."
          : "Could not add content to the draft. Try copying it instead.");
  }
  return <details className="mt-1">
    <summary className="cursor-pointer text-muted-foreground">Browse server content</summary>
    <div className="mt-2 flex min-w-0 flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        {capabilities.includes("resources") ? <>
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void request("list_resources")}>List Resources</Button>
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void request("list_resource_templates")}>List Templates</Button>
        </> : null}
        {capabilities.includes("prompts") ? <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void request("list_prompts")}>List Prompts</Button> : null}
      </div>
      {busy ? <span role="status" className="text-muted-foreground">Loading MCP content…</span> : null}
      {error ? <span role="alert" className="text-destructive">{error}</span> : null}
      {stale ? <span role="status" className="text-muted-foreground">Server content changed. Refresh before using it.</span> : null}
      {items ? <div className="max-h-44 overflow-y-auto">
        {items.length === 0 ? <p className="text-muted-foreground">No entries found.</p> : null}
        {items.slice(0, visibleCount).map((item, index) => {
          const name = typeof item.name === "string" ? item.name : "Untitled";
          const itemUri = typeof item.uri === "string" ? item.uri : "";
          const template = typeof item.uriTemplate === "string" ? item.uriTemplate : "";
          return <div key={`${name}-${index}`} className="flex flex-wrap items-center gap-2 py-1">
            <span className="break-all">{name}{template ? ` · ${template}` : ""}</span>
            {kind === "resources" && itemUri ? <Button type="button" size="sm" variant="outline" disabled={busy || stale} onClick={() => { setUri(itemUri); void request("read_resource", { uri: itemUri }); }}>Read</Button> : null}
            {kind === "prompts" && typeof item.name === "string" ? <Button type="button" size="sm" variant="outline" disabled={busy || stale} onClick={() => { setPrompt(item); setArguments({}); setResult(null); }}>Select</Button> : null}
          </div>;
        })}
        {items.length > visibleCount ? <div className="flex items-center gap-2"><span className="text-muted-foreground">Showing {visibleCount} of {items.length} entries.</span><Button type="button" size="sm" variant="outline" onClick={() => setVisibleCount((count) => count + 200)}>Show More</Button></div> : null}
      </div> : null}
      {kind === "templates" && capabilities.includes("resources") ? <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); if (uri && !stale) void request("read_resource", { uri }); }}>
        <label className="min-w-0 flex-1">Resource URI<Input value={uri} onChange={(event) => setUri(event.target.value)} maxLength={4096} /></label>
        <Button type="submit" size="sm" variant="outline" disabled={busy || stale || !uri}>Read Resource</Button>
      </form> : null}
      {promptName ? <form className="flex flex-col gap-2" onSubmit={(event) => { event.preventDefault(); if (!stale) void request("get_prompt", { name: promptName, arguments: arguments_ }); }}>
        <span className="break-all">{promptName}</span>
        {promptArguments.map((argument, index) => {
          const name = argument.name as string;
          return <label key={`${name}-${index}`} className="break-all">{name}{argument.required === true ? " (required)" : ""}<Input value={arguments_[name] ?? ""} required={argument.required === true} maxLength={8192} onChange={(event) => setArguments((previous) => ({ ...previous, [name]: event.target.value }))} /></label>;
        })}
        <Button type="submit" size="sm" variant="outline" className="self-start" disabled={busy || stale}>Get Prompt</Button>
      </form> : null}
      {result !== null ? <div className="min-w-0 space-y-2">
        {resourceUnverified ? <p role="status" className="text-muted-foreground">Resource updates could not be verified. Read it again before using it.</p> : null}
        {readable.map((item, index) => <div key={index}><p className="break-all text-muted-foreground">{item.label}</p><pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-background p-2 font-sans">{item.text}</pre></div>)}
        {!readable.length ? <p className="text-muted-foreground">This result has no text content. Open the full response to inspect it.</p> : null}
        {readable.length ? <><p className="text-muted-foreground">Review server content before sharing it with an agent.</p><Button type="button" size="sm" variant="outline" disabled={stale} onClick={addToDraft}>Add to Draft</Button></> : null}
        {draftNotice ? <p role="status">{draftNotice}</p> : null}
        <details><summary className="cursor-pointer text-muted-foreground">View full response</summary><pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded bg-background p-2">{JSON.stringify(result, null, 2)}</pre></details>
      </div> : null}
    </div>
  </details>;
}
