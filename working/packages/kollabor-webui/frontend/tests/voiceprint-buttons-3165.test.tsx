// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, type EngineApi, type PanelField, type PanelForm, type Session } from "@/api";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

import { PanelHost } from "@/components/panels/PanelHost";

let host: HTMLDivElement;
let root: Root;
const session = { session_id: "chat", workspace: "/work" } satisfies Session;
const poll = { action: "voiceprint_progress", every_s: 1 };

const form = (voiceprint: Partial<PanelField>, extra: Partial<PanelForm> = {}): PanelForm => ({
  panel: "voice",
  kind: "form",
  title: "Voice Configuration",
  sections: [{
    id: "filters",
    title: "Echo and Speaker",
    fields: [
      { path: "speaker_gate", type: "checkbox", label: "Speaker Gate", value: false, editable: true },
      { path: "voiceprint", type: "label", label: "Voiceprint", editable: false, ...voiceprint },
    ],
  }],
  actions: [{ id: "save", label: "Save for This Device", targets: ["device"] }],
  ...extra,
});
const idle = form({ value: "None yet", actions: [{ id: "record_voiceprint", label: "Record Voiceprint" }] });
const recording = (seconds: number) => form({
  value: `Recording: ${seconds} of 30 seconds`,
  progress: seconds / 30,
  help: "Read this aloud.",
  body: "On quiet mornings I make coffee.",
  actions: [{ id: "cancel_voiceprint", label: "Cancel" }],
}, { poll });
const saved = form({
  value: "Saved from 31 seconds of speech",
  actions: [
    { id: "record_voiceprint", label: "Record Again" },
    { id: "delete_voiceprint", label: "Delete", confirm: "This cannot be undone." },
  ],
});

async function open(first: PanelForm, answers: Record<string, () => unknown>) {
  const api = {
    getPanel: vi.fn(async () => first),
    panelAction: vi.fn(async (_session: string, _panel: string, action: string, _payload?: unknown) => answers[action]()),
  };
  await act(async () => root.render(
    <PanelHost api={api as unknown as EngineApi} session={session} profiles={[]} open onOpenChange={() => {}}
      tab="voice" onTabChange={() => {}} intent={null} onChanged={() => {}} onSessionUpdated={() => {}} />,
  ));
  await act(async () => {});
  return api;
}
const button = (label: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.trim() === label);
async function click(label: string) {
  const found = button(label);
  if (!found) throw new Error(`Missing button: ${label}`);
  await act(async () => found.click());
  await act(async () => {});
}
const second = () => act(async () => { await vi.advanceTimersByTimeAsync(1000); });
const bar = () => document.querySelector('[role="progressbar"]');

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.useRealTimers();
});

it("records from the row, counts by itself and keeps unsaved edits", async () => {
  const steps = [recording(12), saved];
  const api = await open(idle, {
    record_voiceprint: () => ({ ok: true, panel: recording(0) }),
    voiceprint_progress: () => {
      const panel = steps.shift()!;
      return { ok: true, message: panel === saved ? "Voiceprint saved." : "", panel };
    },
  });
  await act(async () => document.querySelector<HTMLElement>('[role="switch"]')!.click());
  await click("Record Voiceprint");
  expect(api.panelAction).toHaveBeenLastCalledWith("chat", "voice", "record_voiceprint", {});
  expect(document.body.textContent).toContain("Read this aloud.On quiet mornings I make coffee.");
  expect(bar()?.getAttribute("aria-valuenow")).toBe("0");
  await second();
  expect(bar()?.getAttribute("aria-valuenow")).toBe("40");
  await second();
  expect(bar()).toBeNull();
  expect(document.querySelector('[role="status"]')?.textContent).toContain("Voiceprint saved.");
  expect(document.body.textContent).toContain("1 unsaved change");
  const asked = api.panelAction.mock.calls.length;
  await second();
  expect(api.panelAction.mock.calls.length).toBe(asked);
});

it("brings the text to read into view once, when the recording starts", async () => {
  const shown: string[] = [];
  Element.prototype.scrollIntoView = function scrollIntoView(this: Element) { shown.push(this.textContent ?? ""); };
  await open(idle, {
    record_voiceprint: () => ({ ok: true, panel: recording(0) }),
    voiceprint_progress: () => ({ ok: true, panel: recording(12) }),
  });
  await click("Record Voiceprint");
  await second();
  await second();
  expect(shown).toHaveLength(1);
  expect(shown[0]).toContain("On quiet mornings I make coffee.");
});

it("picks up a recording that is already running when Settings opens", async () => {
  await open(recording(3), { voiceprint_progress: () => ({ ok: true, panel: recording(15) }) });
  expect(bar()?.getAttribute("aria-valuenow")).toBe("10");
  await second();
  expect(bar()?.getAttribute("aria-valuenow")).toBe("50");
});

it("keeps counting after one answer is lost", async () => {
  let lost = true;
  await open(recording(3), {
    voiceprint_progress: () => {
      if (lost) { lost = false; throw new ApiError("daemon unreachable (TimeoutError)", 502, null); }
      return { ok: true, panel: recording(15) };
    },
  });
  await second();
  expect(document.querySelector('[role="status"]')?.textContent).toContain("daemon unreachable");
  await second();
  expect(bar()?.getAttribute("aria-valuenow")).toBe("50");
  expect(document.querySelector('[role="status"]')).toBeNull();
});

it("asks before it deletes", async () => {
  const api = await open(saved, { delete_voiceprint: () => ({ ok: true, message: "Voiceprint deleted", panel: idle }) });
  await click("Delete");
  expect(api.panelAction).not.toHaveBeenCalled();
  expect(document.body.textContent).toContain("This cannot be undone.");
  await click("Confirm");
  expect(api.panelAction).toHaveBeenCalledWith("chat", "voice", "delete_voiceprint", {});
  expect(document.body.textContent).toContain("None yet");
});
