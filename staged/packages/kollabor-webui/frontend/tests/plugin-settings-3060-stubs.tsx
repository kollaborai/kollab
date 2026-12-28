import { useSyncExternalStore } from "react";
import type { PluginEntry } from "../src/plugins/sdk";

export const FieldRenderer = () => null;
export const serializeDraft = () => ({});

export const PLUGIN_TRUST_NOTICE = "";
export const PluginInstallDialog = () => null;
export const describeUses = () => ({ throughKollab: [], onItsOwn: [], other: [] });

export const PluginMount = () => null;
export const PluginFailure = () => null;
export const PluginRendererSurface = () => null;

let inventory = { entries: [] as PluginEntry[], error: null as string | null, serverTimeOffsetSeconds: 0 };
const listeners = new Set<() => void>();

export function setPluginSettingsProofInventory(entries: PluginEntry[]): void {
  inventory = { entries, error: null, serverTimeOffsetSeconds: 0 };
  for (const listener of listeners) listener();
}

export function usePluginInventory() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => inventory,
    () => inventory,
  );
}

export const listedPluginEntries = () => inventory.entries;
export const refreshPlugins = async () => {};
export const retryPlugin = () => {};
export const inPhoneApp = () => false;
