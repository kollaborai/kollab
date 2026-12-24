import { useEffect, useState } from "react";
import type { EngineApi } from "@/api";
import type { PluginInventoryResponse } from "@/plugins/sdk";
import { settingsValues } from "@/plugins/settings";
import { Button } from "@/components/ui/button";
import { FieldRenderer, type Draft } from "./FieldRenderer";
import { messageOf } from "./useAgentDefinitionSaveQueue";

export function RemotePluginSettings({ api, readOnly, onDirtyChange }: {
  api: EngineApi;
  readOnly: boolean;
  onDirtyChange: (count: number) => void;
}) {
  const [inventory, setInventory] = useState<PluginInventoryResponse>();
  const [selected, setSelected] = useState<number>(0);
  const [draft, setDraft] = useState<Draft>({});
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const entry = inventory?.plugins[selected];
  const path = entry ? `/plugins/${encodeURIComponent(entry.id)}/settings?kind=${entry.kind}` : null;

  const dirtyCount = Object.keys(draft).length;
  useEffect(() => { onDirtyChange(dirtyCount); }, [dirtyCount, onDirtyChange]);
  useEffect(() => () => onDirtyChange(0), [onDirtyChange]);

  useEffect(() => {
    const abort = new AbortController();
    void api.json<PluginInventoryResponse>("/plugins", { signal: abort.signal })
      .then((result) => { if (!abort.signal.aborted) setInventory(result); })
      .catch((reason) => { if (!abort.signal.aborted) setError(messageOf(reason)); });
    return () => abort.abort();
  }, [api]);

  useEffect(() => {
    const abort = new AbortController();
    setDraft({});
    setValues({});
    if (path) void api.json<Record<string, unknown>>(path, { signal: abort.signal })
      .then((result) => { if (!abort.signal.aborted) setValues(result); })
      .catch((reason) => { if (!abort.signal.aborted) setError(messageOf(reason)); });
    return () => abort.abort();
  }, [api, path]);

  async function save() {
    if (!entry || !path || readOnly) return;
    setBusy(true);
    setError(undefined);
    try {
      setValues(await api.json<Record<string, unknown>>(path, { method: "PUT", body: JSON.stringify(settingsValues(entry, draft)) }));
      setDraft({});
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  async function toggleBuiltIn() {
    if (!entry || entry.kind !== "built-in" || readOnly || busy) return;
    setBusy(true);
    setError(undefined);
    try {
      const action = entry.enabled ? "disable" : "enable";
      const result = await api.json<{ enabled: boolean }>(
        `/plugins/${encodeURIComponent(entry.id)}/${action}?kind=built-in`,
        { method: "POST" },
      );
      setInventory((current) => current && {
        ...current,
        plugins: current.plugins.map((plugin) => plugin.id === entry.id && plugin.kind === entry.kind
          ? { ...plugin, enabled: result.enabled }
          : plugin),
      });
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-0 space-y-4 overflow-y-auto px-4 py-3 sm:px-6">
      {error ? <p role="alert" className="text-destructive break-words text-sm">{error}</p> : null}
      {inventory?.plugins.length ? <>
        <label className="grid gap-2 text-sm font-medium">
          Plugin
          <select value={selected} disabled={busy} onChange={(event) => {
            if (dirtyCount && !window.confirm("Discard unsaved plugin settings?")) return;
            setSelected(Number(event.target.value));
          }} className="bg-background border-input w-full rounded-md border p-2">
            {inventory.plugins.map((plugin, index) => <option key={`${plugin.kind}:${plugin.id}`} value={index}>{plugin.name}</option>)}
          </select>
        </label>
        {entry?.kind === "built-in" ? (
          <Button type="button" variant="outline" size="sm" role="switch"
            aria-label={`Enable ${entry.name}`} aria-checked={entry.enabled}
            disabled={readOnly || busy} onClick={() => void toggleBuiltIn()}>
            {entry.enabled ? "Enabled" : "Disabled"}
          </Button>
        ) : null}
        {entry?.settings?.filter((field) => !field.secret).map((field) => {
          const savedKey = entry.kind === "built-in" ? field.path : field.path.slice(`plugin-values.${entry.id}.`.length);
          return (
            <FieldRenderer key={field.path} field={{ ...field, value: Object.hasOwn(values, savedKey) ? values[savedKey] : field.value }}
              disabled={readOnly || busy} draft={draft} onChange={setDraft} />
          );
        })}
        {dirtyCount > 0 ? <Button type="button" size="sm" disabled={readOnly || busy} onClick={() => void save()}>Save Changes</Button> : null}
      </> : inventory ? <p className="text-muted-foreground text-sm">No plugins found on this device.</p> : null}
    </div>
  );
}
