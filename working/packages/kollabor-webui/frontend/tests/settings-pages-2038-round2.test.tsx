// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, PanelWizard } from "@/api";
import { CronJobsPanel } from "@/components/panels/CronJobsPanel";
import { WizardSteps } from "@/components/panels/WizardSteps";
import { PluginsSettings } from "@/plugins/settings";
import { createPluginLoader } from "@/plugins/loader";
import { pluginRegistry } from "@/plugins/registry";
import type { PluginEntry, PluginInventoryResponse } from "@/plugins/sdk";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

describe("settings pages follow the design, round 2 (#2038)", () => {
  it("lists Setup providers as options and marks the selected provider", () => {
    const panel = {
      panel: "setup",
      kind: "wizard",
      title: "Setup",
      steps: [{
        id: "provider",
        title: "Provider",
        // Same shape as kollabor/panels/setup.py SetupPanel.describe(): a dropdown of provider labels.
        fields: [{
          path: "provider",
          type: "dropdown",
          label: "Provider",
          value: "Anthropic (Claude)",
          options: [
            "Anthropic (Claude)",
            "OpenAI (API key)",
            "OpenAI (sign in with ChatGPT)",
            "Google Gemini",
            "OpenRouter (100+ models)",
            "Custom / Local (OpenAI-compatible)",
          ],
          editable: true,
        }],
      }],
      actions: [],
    } as unknown as PanelWizard;

    act(() => root.render(<WizardSteps panel={panel} draft={{}} step={0} errors={{}} busy={false} onDraftChange={() => {}} onStepChange={() => {}} onAction={() => {}} />));

    const options = host.querySelector('[role="group"][aria-label="Provider"]');
    expect(options?.querySelectorAll('button[aria-pressed]')).toHaveLength(6);
    expect(options?.querySelector('button[aria-pressed="true"]')?.textContent).toContain("Anthropic (Claude)");
  });

  it("shows each plugin's On/Off state once in the list row", async () => {
    const entry = (id: string, kind: "installed" | "built-in", enabled: boolean) => ({
      id, name: id, kind, enabled, shadowed: false, state: enabled ? "ok" : "off", error: null, web: null,
      contributes: { menu: [], views: [], pages: [], modals: [], slash: [], renderers: [] }, services: [],
      omitted: { services: 0, uses: 0, granted: 0, settings: 0, setting_options: 0, option_labels: 0, contributions: 0 }, settings: [],
    }) as PluginEntry;
    const entries = [entry("stopped-addon", "installed", false), entry("core", "built-in", true)];
    const loader = createPluginLoader(pluginRegistry, {
      list: async () => ({ plugins: entries as PluginInventoryResponse["plugins"] }),
      importModule: async () => ({}), fetchText: async () => "", loadCode: false,
      api: { request: async () => new Response(), stream: async () => {} },
    });
    await loader.refresh();
    await act(async () => root.render(<PluginsSettings api={{} as EngineApi} />));

    const installed = [...host.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === "stopped-addon");
    const builtin = [...host.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === "core");
    expect(installed?.textContent?.match(/Off/g)).toHaveLength(1);
    expect(builtin?.textContent?.match(/On/g)).toHaveLength(1);
    expect(installed?.querySelector("span")?.textContent).toBe("stopped-addon");
  });

  it("shows Agent Cron Jobs with an icon-only Refresh button", async () => {
    const api = {
      listSchedules: async () => ({ schedules: [], file: "~/.kollab/schedules.json" }),
      listHubCronJobs: async () => ({ jobs: [], count: 0, agents_responded: [], agents_unavailable: [], agents_errors: {} }),
    } as unknown as EngineApi;
    await act(async () => root.render(<CronJobsPanel api={api} />));
    await act(async () => {});

    const refresh = host.querySelector('button[aria-label="Refresh cron jobs"]');
    expect(host.textContent).toContain("Agent Cron Jobs");
    expect(refresh).toBeTruthy();
    expect(refresh?.textContent?.trim()).toBe("");
    expect(host.querySelector('button[aria-label="Refresh schedules"]')).toBeTruthy();
  });
});
