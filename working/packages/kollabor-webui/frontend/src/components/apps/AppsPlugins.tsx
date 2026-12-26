import { useState } from "react";
import type { EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { PluginInstallDialog } from "@/plugins/install";
import { refreshPlugins, retryPlugin, usePluginInventory } from "@/plugins/loader";
import { usePlugins, type PluginRecord } from "@/plugins/registry";
import type { PluginEntry } from "@/plugins/sdk";
import { pluginRowControls, pluginStatus, SURFACE_LABELS } from "@/plugins/settings";
import { inPhoneApp } from "@/utils/page-route";
import { AppIcon } from "./AppIcon";

const keyOf = (entry: PluginEntry) => `${entry.kind}:${entry.id}:${entry.source ?? ""}`;

/** The plugins this section lists: installed and development ones. Built-in plugins stay in Settings. */
export function useAppsPlugins(query: string, installedOnly: boolean) {
  const entries = usePluginInventory().entries.filter((entry) => entry.kind !== "built-in");
  const rows = query
    ? entries.filter((entry) => `${entry.name} ${entry.description ?? ""}`.toLowerCase().includes(query))
    : entries;
  // A search or the Installed filter hides the section when it has nothing to show.
  const show = rows.length > 0 || (!query && !installedOnly);
  return { rows, show, empty: entries.length === 0 };
}

export function AppsPlugins({ api, plugins, onManagePlugins }: {
  api: EngineApi;
  plugins: ReturnType<typeof useAppsPlugins>;
  onManagePlugins?: () => void;
}) {
  const records = new Map<string, PluginRecord>(usePlugins().plugins.map((record) => [keyOf(record.entry), record]));
  const [installing, setInstalling] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const remote = inPhoneApp(window.location.pathname);

  const toggle = async (entry: PluginEntry, on: boolean) => {
    if (!on && entry.services.length > 0 && !window.confirm(`Turning off ${entry.name} stops its background processes. Turn it off?`)) return;
    setBusy(keyOf(entry));
    setError(null);
    try {
      await api.json(`/plugins/${encodeURIComponent(entry.id)}/${on ? "enable" : "disable"}?kind=${encodeURIComponent(entry.kind)}`, { method: "POST" });
      await refreshPlugins();
    } catch {
      setError(`Could not turn ${entry.name} ${on ? "on" : "off"}. Try again from Settings.`);
      await refreshPlugins();
    } finally {
      setBusy(null);
    }
  };

  return (
    <section aria-labelledby="apps-plugins" className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <h3 id="apps-plugins" className="text-sm font-semibold">Plugins</h3>
        <div className="flex items-center gap-1">
          {onManagePlugins ? (
            <Button type="button" size="xs" variant="ghost" className="text-muted-foreground hover:text-foreground" onClick={onManagePlugins}>
              Manage Built In Plugins
            </Button>
          ) : null}
          {!remote ? (
            <Button type="button" size="xs" variant="ghost" className="text-muted-foreground hover:text-foreground" onClick={() => setInstalling(true)}>
              Add Plugin
            </Button>
          ) : null}
        </div>
      </div>
      {error ? <p role="alert" className="text-destructive text-xs break-words">{error}</p> : null}
      {plugins.empty ? (
        <p className="text-muted-foreground rounded-xl bg-foreground/[0.035] px-3 py-2.5 text-sm">No plugins installed yet.</p>
      ) : (
        <ul className="grid grid-cols-1 items-start gap-x-6 gap-y-1 md:grid-cols-2">
          {plugins.rows.map((entry) => {
            const record = records.get(keyOf(entry));
            const status = pluginStatus(entry, record);
            const problem = status !== "On" && status !== "Off";
            const { switchEnabled } = pluginRowControls(entry, remote);
            const failed = record?.status === "failed" || entry.state === "error";
            return (
              <li key={keyOf(entry)}>
                <div className="hover:bg-accent/50 flex min-w-0 items-center gap-3 rounded-xl p-2 transition-colors">
                  <AppIcon row={{ label: entry.name, icon: null }} />
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="flex min-w-0 flex-wrap items-baseline gap-x-1.5">
                      <span className="min-w-0 truncate text-sm font-medium">{entry.name}</span>
                      {entry.surface ? <span className="text-muted-foreground text-xs">Works In: {SURFACE_LABELS[entry.surface]}</span> : null}
                    </span>
                    {entry.services.length ? (
                      <span className="text-muted-foreground text-xs">
                        {entry.services.length} Background Process{entry.services.length === 1 ? "" : "es"}
                      </span>
                    ) : null}
                    {entry.description ? <span className="text-muted-foreground min-w-0 truncate text-xs">{entry.description}</span> : null}
                    {problem ? <span className="text-destructive text-xs">{status}</span> : null}
                  </span>
                  {failed ? (
                    <Button type="button" size="xs" variant="outline" onClick={() => retryPlugin(entry.id)}>Retry</Button>
                  ) : null}
                  <Switch
                    aria-label={`${entry.name} enabled`}
                    checked={entry.enabled}
                    disabled={!switchEnabled || busy !== null}
                    onCheckedChange={(on) => void toggle(entry, on)}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {installing ? (
        <PluginInstallDialog
          api={api}
          action="install"
          onClose={() => setInstalling(false)}
          onApplied={refreshPlugins}
          onRestoreFocus={() => undefined}
        />
      ) : null}
    </section>
  );
}
