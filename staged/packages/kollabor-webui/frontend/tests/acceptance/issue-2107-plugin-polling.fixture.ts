import { createElement } from "react";
import { createRoot } from "react-dom/client";
import { useRemote, type PluginApi } from "../../src/plugins/sdk";

type PollObservation = { sequence: number; hidden: boolean; visibilityState: string };

declare global {
  interface Window {
    __issue2107PollCalls: PollObservation[];
    __issue2107VisibilityEvents: string[];
  }
}

window.__issue2107PollCalls = [];
window.__issue2107VisibilityEvents = [];
document.addEventListener("visibilitychange", () => {
  window.__issue2107VisibilityEvents.push(document.visibilityState);
});

const pluginApi = {
  id: "issue-2107-polling-proof",
  api: {
    get: async (_path: string, _signal?: AbortSignal) => {
      const observation = {
        sequence: window.__issue2107PollCalls.length + 1,
        hidden: document.hidden,
        visibilityState: document.visibilityState,
      };
      window.__issue2107PollCalls.push(observation);
      return { count: observation.sequence };
    },
  },
  events: { on: () => () => {} },
} as unknown as PluginApi;

function PollingProof() {
  const remote = useRemote<{ count: number }>(pluginApi, "/count", { everyMs: 1_000 });
  const count = remote.data?.count ?? 0;
  return createElement(
    "main",
    null,
    createElement("h1", null, "Plugin polling visibility proof (#2107)"),
    createElement("p", null, "This fixture mounts the real useRemote hook with a local API stub."),
    createElement("p", { id: "latest-count" }, `Latest API response: ${count}`),
    createElement("dl", null,
      createElement("dt", null, "API calls before hiding"), createElement("dd", { id: "before-hidden" }, "pending"),
      createElement("dt", null, "API calls after hidden interval"), createElement("dd", { id: "after-hidden" }, "pending"),
      createElement("dt", null, "Calls after returning visible"), createElement("dd", { id: "after-visible" }, "pending"),
      createElement("dt", null, "Calls after visible polling interval"), createElement("dd", { id: "after-visible-interval" }, "pending"),
    ),
    createElement("div", { id: "proof-status", "aria-live": "polite" }, "Waiting for browser proof…"),
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("The plugin polling proof root is missing.");
createRoot(root).render(createElement(PollingProof));
