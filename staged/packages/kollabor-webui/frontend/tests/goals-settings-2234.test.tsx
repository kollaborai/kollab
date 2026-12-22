// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { GoalsSettings } from "../src/components/panels/GoalsSettings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const values: Record<string, unknown> = { auto_turn_limit: 0, auto_time_limit_s: 0, token_budget: 0, reviewer_enabled: true, reviewer_prompt: "", reviewer_profile: "" };
const panel = { kind: "form", sections: [{ title: "Goals", fields: Object.entries(values).map(([key, value]) => ({ path: `goals.${key}`, value, editable: true })) }] };
const api = { getPanel: vi.fn(async () => panel), panelAction: vi.fn(async () => ({ ok: true })) };
const host = document.createElement("div");
document.body.append(host);
const root = createRoot(host);
afterEach(() => { act(() => root.render(null)); api.panelAction.mockClear(); });

Element.prototype.scrollIntoView = () => {};
Element.prototype.hasPointerCapture = () => false;
Element.prototype.releasePointerCapture = () => {};

const setInput = async (el: HTMLInputElement, text: string) => {
  await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, text); el.dispatchEvent(new Event("input", { bubbles: true })); });
};

// The profile picker is the app's Select (a combobox with options), not a native <select> (#2234 mockup).
async function pickProfile(name: string) {
  expect(host.querySelector("select#reviewer_profile")).toBeNull();
  const trigger = host.querySelector<HTMLElement>('#reviewer_profile[role="combobox"]')!;
  expect(trigger).not.toBeNull();
  await act(async () => { trigger.focus(); trigger.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
  const option = [...document.querySelectorAll<HTMLElement>('[role="option"]')].find((o) => o.textContent?.startsWith(name))!;
  await act(async () => { option.focus(); option.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
}

it("uses a switch for the reviewer and takes time as 90m or 4h", async () => {
  await act(async () => { root.render(<GoalsSettings api={api as never} sessionId="s" profiles={[]} />); });
  expect(host.querySelector('#reviewer_enabled[role="switch"]')).not.toBeNull();
  const time = host.querySelector<HTMLInputElement>("#auto_time_limit_s")!;
  await setInput(time, "4h");
  const save = [...host.querySelectorAll("button")].find((button) => button.textContent === "Save Globally")!;
  await act(async () => save.click());
  expect(api.panelAction).toHaveBeenCalledWith("s", "config", "save", expect.objectContaining({ changes: expect.objectContaining({ "goals.auto_time_limit_s": 14400 }) }));
});

it("loads defaults and saves the selected reviewer profile", async () => {
  await act(async () => { root.render(<GoalsSettings api={api as never} sessionId="s" profiles={[{ name: "review", model: "model" } as never]} />); });
  expect(host.querySelectorAll('input[placeholder="Unlimited"]')).toHaveLength(3);
  const prompt = host.querySelector("textarea")!;
  await act(async () => { const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!; setter.call(prompt, "Custom"); prompt.dispatchEvent(new Event("input", { bubbles: true })); });
  expect(host.textContent).toContain("Modified");
  const reset = [...host.querySelectorAll("button")].find((button) => button.textContent?.includes("Reset to default"))!;
  await act(async () => reset.click());
  expect(prompt.value).toBe("");
  await pickProfile("review");
  const save = [...host.querySelectorAll("button")].find((button) => button.textContent === "Save Globally")!;
  await act(async () => save.click());
  expect(api.panelAction).toHaveBeenCalledWith("s", "config", "save", expect.objectContaining({ changes: expect.objectContaining({ "goals.reviewer_profile": "review", "goals.reviewer_prompt": "" }) }));
});
