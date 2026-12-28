import type { PluginRecord } from "./registry";
import type { PluginApi, RendererSpec } from "./sdk";
import { pluginsByEnableOrder } from "./plugin-order";
import { declaredRendererIds } from "./plugin-declarations";

/** A renderer a loaded plugin declared, with that plugin's `k` and record. */
export type RendererMatch<Spec extends RendererSpec = RendererSpec> = {
  spec: Spec;
  record: PluginRecord;
  k: PluginApi;
};
type ToolRendererSpec = Extract<RendererSpec, { tool: string }>;
type TagRendererSpec = Extract<RendererSpec, { tag: string }>;

export type RendererKind = "tool" | "tag";

export type RendererConflict = {
  kind: RendererKind;
  name: string;
  pluginId: string;
  pluginName: string;
  winnerPluginId: string;
  winnerName: string;
};

function rendererOwnerKey(kind: RendererKind, name: string): string {
  return `${kind}\0${name}`;
}

function declaredRendererKeys(list: readonly unknown[] | undefined): Set<string> {
  const keys = new Set<string>();
  for (const name of declaredRendererIds(list, "tool")) keys.add(rendererOwnerKey("tool", name));
  for (const name of declaredRendererIds(list, "tag")) keys.add(rendererOwnerKey("tag", name));
  return keys;
}

/** Duplicate renderer declarations and their enabled-first owners. */
export function rendererConflicts(plugins: readonly PluginRecord[]): RendererConflict[] {
  const owners = new Map<string, PluginRecord>();
  const conflicts: RendererConflict[] = [];
  for (const record of pluginsByEnableOrder(plugins)) {
    if (!record.entry.web?.entry) continue;
    for (const key of declaredRendererKeys(record.entry.contributes?.renderers)) {
      const winner = owners.get(key);
      if (!winner) {
        owners.set(key, record);
        continue;
      }
      const separator = key.indexOf("\0");
      conflicts.push({
        kind: key.slice(0, separator) as RendererKind,
        name: key.slice(separator + 1),
        pluginId: record.id,
        pluginName: record.name,
        winnerPluginId: winner.id,
        winnerName: winner.name,
      });
    }
  }
  return conflicts;
}

/** Warn which enabled plugin wins each duplicate renderer declaration. */
export function warnRendererConflicts(conflicts: readonly RendererConflict[]): void {
  for (const conflict of conflicts) {
    console.warn(
      `Plugin ${conflict.kind} renderer ${conflict.name} from ${conflict.pluginName} ` +
        `(${conflict.pluginId}) is hidden; ${conflict.winnerName} (${conflict.winnerPluginId}) wins.`,
    );
  }
}

function findRenderer<Spec extends RendererSpec>(
  plugins: readonly PluginRecord[],
  kind: RendererKind,
  name: string,
  claims: (spec: RendererSpec) => spec is Spec,
): RendererMatch<Spec> | null {
  const ordered = pluginsByEnableOrder(plugins);
  const ownerKey = rendererOwnerKey(kind, name);
  const owner = ordered.find(
    (record) => Boolean(record.entry.web?.entry) && declaredRendererKeys(record.entry.contributes?.renderers).has(ownerKey),
  );
  if (!owner?.k) return null;
  const spec = owner.contributions.renderers.find(claims);
  return spec ? { spec, record: owner, k: owner.k } : null;
}

/** The first enabled plugin's tool renderer for `tool`, or null. */
export function findToolRenderer(
  plugins: readonly PluginRecord[],
  tool: string,
): RendererMatch<ToolRendererSpec> | null {
  if (tool === "request_permission") return null;
  return findRenderer(
    plugins,
    "tool",
    tool,
    (spec): spec is ToolRendererSpec => spec.tool === tool,
  );
}

/** The first enabled plugin's tag renderer for `tag`, or null. */
export function findTagRenderer(
  plugins: readonly PluginRecord[],
  tag: string,
): RendererMatch<TagRendererSpec> | null {
  return findRenderer(
    plugins,
    "tag",
    tag,
    (spec): spec is TagRendererSpec => spec.tag === tag,
  );
}

/** Every tag name a loaded plugin renders, once each, in plugin order. */
export function tagRendererNames(plugins: readonly PluginRecord[]): string[] {
  const ordered = pluginsByEnableOrder(plugins);
  const owners = new Map<string, PluginRecord>();
  for (const record of ordered) {
    if (!record.entry.web?.entry) continue;
    for (const key of declaredRendererKeys(record.entry.contributes?.renderers)) {
      if (!key.startsWith(rendererOwnerKey("tag", ""))) continue;
      if (!owners.has(key)) owners.set(key, record);
    }
  }
  const names = new Set<string>();
  for (const record of ordered) {
    if (!record.entry.web?.entry || !record.k) continue;
    for (const spec of record.contributions.renderers) {
      if (spec.tag && owners.get(rendererOwnerKey("tag", spec.tag))?.id === record.id) names.add(spec.tag);
    }
  }
  return [...names];
}
