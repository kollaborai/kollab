import { pluginRegistry, EMPTY_CONTRIBUTIONS } from "../../src/plugins/registry";
import type { PluginRecord, PluginTagRendererProps } from "../../src/plugins/sdk";
import "./chat-store-harness.fixture";

function CardTag({ tag }: PluginTagRendererProps) {
  return <span data-issue-1468-plugin-card="">Card: {tag.content}</span>;
}

const record: PluginRecord = {
  id: "issue-1468-throwaway-plugin",
  name: "Issue 1468 Throwaway Plugin",
  entry: {
    id: "issue-1468-throwaway-plugin",
    name: "Issue 1468 Throwaway Plugin",
    kind: "dev",
    enabled: true,
    shadowed: false,
    state: "ok",
    error: null,
    web: { entry: "web/dist/index.js", style: null, hash: "acceptance-fixture" },
    contributes: {
      menu: [],
      views: [],
      pages: [],
      modals: [],
      slash: [],
      renderers: [{ tag: "card" }],
    },
    services: [],
    omitted: { services: 0, uses: 0, granted: 0, settings: 0, setting_options: 0, option_labels: 0, contributions: 0 },
  },
  status: "ready",
  error: null,
  retries: 0,
  k: {} as PluginRecord["k"],
  contributions: { ...EMPTY_CONTRIBUTIONS, renderers: [{ tag: "card", render: CardTag }] },
};

pluginRegistry.put(record);
