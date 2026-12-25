import { useCallback, useEffect, useState } from "react";
import type { EngineApi, McpServerConfig } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { mcpSettingsError } from "@/components/panels/mcpSettingsErrors";

type Draft = { original: string | null; name: string; type: "stdio" | "http"; target: string; metadataUrl: string; description: string; env: string; enabled: boolean };
type RegistrationDraft = { issuer: string; clientId: string; secret: string; method: "none" | "client_secret_basic" | "client_secret_post" };
const emptyDraft = (): Draft => ({ original: null, name: "", type: "http", target: "", metadataUrl: "", description: "", env: "", enabled: true });

export function McpSettings({ api, readOnly = false }: { api: EngineApi; readOnly?: boolean }) {
  const [servers, setServers] = useState<Record<string, McpServerConfig> | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [registration, setRegistration] = useState<RegistrationDraft | null>(null);

  const load = useCallback(async () => {
    const result = await api.listMcpServers();
    setServers(result.servers);
  }, [api]);
  useEffect(() => {
    let current = true;
    setServers(null);
    setError("");
    void api.listMcpServers().then((result) => { if (current) setServers(result.servers); }, () => {
      if (current) setError("MCP servers could not be loaded.");
    });
    return () => { current = false; };
  }, [api]);

  const edit = (name: string, config: McpServerConfig) => {
    setRegistration(null);
    setDraft({
      original: name, name, type: config.type === "http" ? "http" : "stdio",
      target: config.type === "http" ? config.url ?? "" : config.command ?? "",
      metadataUrl: config.client_metadata_url ?? "",
      description: config.description ?? "", enabled: config.enabled ?? true,
      env: Object.entries(config.env ?? {}).map(([key, value]) => `${key}=${value}`).join("\n"),
    });
  };
  const save = async () => {
    if (readOnly || !draft || busy || registration) return;
    const env: Record<string, string> = {};
    for (const line of draft.env.split("\n")) {
      if (!line.trim()) continue;
      const at = line.indexOf("=");
      if (at < 1) { setError("Enter each environment variable as NAME=value."); return; }
      env[line.slice(0, at).trim()] = line.slice(at + 1);
    }
    const definition: McpServerConfig = {
      type: draft.type, description: draft.description, enabled: draft.enabled, env,
      ...(draft.type === "http" ? { url: draft.target, client_metadata_url: draft.metadataUrl.trim() || null } : { command: draft.target }),
    };
    setBusy(true); setError("");
    try {
      if (draft.original) await api.updateMcpServer(draft.original, definition);
      else await api.createMcpServer({ ...definition, name: draft.name });
      await load(); setDraft(null); setRegistration(null);
    } catch (reason) { setError(mcpSettingsError(reason, "The server could not be saved. Check its name and connection details.")); }
    finally { setBusy(false); }
  };
  const saveRegistration = async () => {
    const name = draft?.original;
    const revision = name ? servers?.[name]?.connection_revision : undefined;
    if (readOnly || busy || !name || !registration) return;
    if (!revision) { setError("Reopen Edit to update this server's sign-in settings."); return; }
    const saved = servers?.[name];
    if (draft.target !== saved?.url || (draft.metadataUrl.trim() || null) !== (saved.client_metadata_url ?? null)) {
      setError("Save server changes before configuring its client registration."); return;
    }
    if (!registration.issuer.trim() || !registration.clientId.trim() || (registration.method !== "none" && !registration.secret)) {
      setError("Enter the authorization issuer, client ID, and any required client secret."); return;
    }
    setBusy(true); setError("");
    try {
      await api.setMcpClientRegistration(name, {
        revision, issuer: registration.issuer.trim(), client_id: registration.clientId,
        client_secret: registration.method === "none" ? null : registration.secret,
        token_endpoint_auth_method: registration.method,
      });
      setRegistration(null);
      try { await load(); }
      catch { setError("Client registration was saved, but settings could not be refreshed. Reopen Settings to check it."); }
    } catch (reason) {
      setError(mcpSettingsError(reason, "The client registration could not be saved. Check its details and try again."));
    } finally { setBusy(false); }
  };
  const remove = async (name: string) => {
    if (busy || !window.confirm(`Remove ${name} from MCP settings? Active sessions may remain connected until disconnected.`)) return;
    setBusy(true); setError("");
    try { await api.deleteMcpServer(name); await load(); }
    catch (reason) { setError(mcpSettingsError(reason, "The server could not be removed.")); }
    finally { setBusy(false); }
  };
  const setEnabled = async (name: string, server: McpServerConfig) => {
    if (busy) return;
    setBusy(true); setError("");
    try { await api.updateMcpServer(name, { ...server, enabled: server.enabled === false }); await load(); }
    catch (reason) { setError(mcpSettingsError(reason, "The server setting could not be changed.")); }
    finally { setBusy(false); }
  };

  return <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 py-4 text-sm sm:px-6">
    {error ? <p role="alert" className="text-destructive">{error}</p> : null}
    {servers === null && !error ? <p role="status">Loading MCP servers…</p> : null}
    {servers && Object.keys(servers).length === 0 ? <p className="text-muted-foreground">No MCP servers configured.</p> : null}
    {servers && Object.entries(servers).map(([name, server]) => <div key={name} className="flex flex-wrap items-center justify-between gap-2 border-b py-2">
      <div className="min-w-0"><div className="break-words font-medium">{name}</div><div className="text-muted-foreground">{server.type === "http" ? "Remote HTTP" : "Local Process"} · {server.enabled === false ? "Disabled" : "Enabled"}</div>{server.url_requires_reentry ? <div className="text-muted-foreground">Edit the URL to remove embedded credentials.</div> : null}</div>
      {!readOnly ? <div className="flex flex-wrap gap-2"><Button type="button" size="sm" variant="outline" onClick={() => void setEnabled(name, server)} disabled={busy || server.url_requires_reentry}>{server.enabled === false ? "Enable" : "Disable"}</Button><Button type="button" size="sm" variant="outline" onClick={() => edit(name, server)}>Edit</Button><Button type="button" size="sm" variant="outline" onClick={() => void remove(name)} disabled={busy}>Remove</Button></div> : null}
    </div>)}
    {!readOnly && !draft ? <Button type="button" size="sm" className="self-start" onClick={() => setDraft(emptyDraft())}>Add Server</Button> : null}
    {draft ? <form className="flex flex-col gap-3" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <h3 className="font-semibold">{draft.original ? `Edit ${draft.name}` : "Add Server"}</h3>
      <label>Server Name<Input value={draft.name} disabled={Boolean(draft.original) || busy} onChange={(event) => setDraft({ ...draft, name: event.target.value })} required /></label>
      <label>Transport<select className="w-full rounded-md border bg-background p-2" value={draft.type} onChange={(event) => { setRegistration(null); setDraft({ ...draft, type: event.target.value as Draft["type"], target: "" }); }}><option value="http">Remote HTTP</option><option value="stdio">Local Process</option></select></label>
      <label>{draft.type === "http" ? "Server URL" : "Server Command"}<Input value={draft.target} onChange={(event) => setDraft({ ...draft, target: event.target.value })} required /></label>
      {draft.original && servers?.[draft.original]?.url_requires_reentry ? <p className="text-destructive text-xs">Re-enter the full URL without embedded credentials before saving.</p> : null}
      {draft.type === "http" ? <p className="text-muted-foreground text-xs">URL query parameters are hidden after saving and kept in this computer's credential storage. Use sign-in for credentials when available.</p> : null}
      {draft.type === "http" ? <details className="rounded-md border p-3">
        <summary className="cursor-pointer">Advanced sign-in</summary>
        <label className="mt-3 block">Client metadata URL (optional)<Input name="client-metadata-url" type="url" value={draft.metadataUrl} disabled={busy} onChange={(event) => setDraft({ ...draft, metadataUrl: event.target.value })} /></label>
        <p className="mt-2 text-muted-foreground text-xs">This public address is sent to the sign-in provider. Do not put credentials in it.</p>
        {!readOnly && draft.original ? <div className="mt-4 flex flex-col gap-3" onKeyDown={(event) => {
          if (registration && event.key === "Enter") { event.preventDefault(); void saveRegistration(); }
        }}>
          <p className="text-muted-foreground text-xs">{servers?.[draft.original]?.has_client_registration
            ? "A client registration is saved. Enter all details to replace it."
            : "If your provider gave you a registered client, enter its details here."}</p>
          {!registration ? <Button type="button" size="sm" variant="outline" className="self-start" disabled={busy} onClick={() => setRegistration({ issuer: "", clientId: "", secret: "", method: "client_secret_basic" })}>{servers?.[draft.original]?.has_client_registration ? "Replace client registration" : "Set up client registration"}</Button> : <>
            <p className="text-muted-foreground text-xs">For sign-in on this computer, register http://127.0.0.1/callback with your provider. Kollab chooses a local port, so the provider must accept loopback port changes.</p>
            <p className="text-muted-foreground text-xs">A saved client registration can be replaced, but removal is not available yet. It blocks deleting the server or changing its URL or transport.</p>
            <p className="text-muted-foreground text-xs">Set up the client registration on the computer running Kollab.</p>
            <label>Authorization issuer<Input name="registration-issuer" type="url" value={registration.issuer} disabled={busy} onChange={(event) => setRegistration({ ...registration, issuer: event.target.value })} /></label>
            <label>Client ID<Input name="registration-client-id" value={registration.clientId} disabled={busy} onChange={(event) => setRegistration({ ...registration, clientId: event.target.value })} /></label>
            <label>Client authentication<select className="w-full rounded-md border bg-background p-2" value={registration.method} disabled={busy} onChange={(event) => setRegistration({ ...registration, method: event.target.value as RegistrationDraft["method"], secret: "" })}><option value="client_secret_basic">Client secret (Basic)</option><option value="client_secret_post">Client secret (POST)</option><option value="none">Public client</option></select></label>
            {registration.method !== "none" ? <label>Client secret<Input name="registration-secret" type="password" autoComplete="off" value={registration.secret} disabled={busy} onChange={(event) => setRegistration({ ...registration, secret: event.target.value })} /></label> : null}
            <div className="flex gap-2"><Button type="button" size="sm" disabled={busy} onClick={() => void saveRegistration()}>Save client registration</Button><Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => setRegistration(null)}>Cancel registration</Button></div>
          </>}
        </div> : !draft.original ? <p className="mt-3 text-muted-foreground text-xs">Save the server first to configure a registered client.</p> : null}
      </details> : null}
      <label>Description<Input value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} /></label>
      {draft.type === "stdio" ? <label>Environment Variables<textarea className="min-h-16 w-full rounded-md border bg-background p-2" value={draft.env} onChange={(event) => setDraft({ ...draft, env: event.target.value })} placeholder="NAME=value, one per line" /></label> : null}
      <label className="flex items-center gap-2"><input type="checkbox" checked={draft.enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} />Enabled</label>
      <div className="flex gap-2"><Button type="submit" size="sm" disabled={busy || registration !== null}>Save Server</Button><Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => { setRegistration(null); setDraft(null); }}>Cancel</Button></div>
    </form> : null}
  </div>;
}
