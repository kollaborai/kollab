// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { AgentPoolEntry, EngineApi, GemAppearance } from "@/api";
import { AvatarImageProvider } from "@/components/agents/Avatar";
import { AgentAppearance } from "@/components/gems/GemStudio";
import { GemAppearanceProvider } from "@/components/gems/gem-appearance";
import { resolveActivity } from "@/components/mascots/activity";
import type { MascotActivity, MascotMappedActivity } from "@/components/mascots/types";
import { TooltipProvider } from "@/components/ui/tooltip";
import catalog from "./fixtures/mascot-catalog-response-2631.json";
import clay from "../../../../bundles/mascots/examples/clay-walker/local.clay-walker.json";
import puddle from "../../../../bundles/mascots/examples/puddle/local.puddle.json";

const preview = vi.hoisted(() => ({ activities: [] as unknown[] }));
vi.mock("@/components/agents/Avatar", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/agents/Avatar")>();
  return { ...actual, Avatar: (props: React.ComponentProps<typeof actual.Avatar>) => {
    if (props.animationPriority === "active") preview.activities.push(props.activity);
    return <actual.Avatar {...props} />;
  } };
});
vi.mock("@/components/mascots/host", () => ({ mountMascotHost: () => ({ update() {}, dispose() {} }) }));
vi.mock("@/components/gems/GemAvatar", () => ({ GemAvatar: () => <span /> }));

let element: HTMLDivElement;
let root: Root;
let api: EngineApi;
let manifests: Record<string, Partial<Record<MascotMappedActivity, unknown>>>;
const agent: AgentPoolEntry = { name: "lapis" };
const picked = (id: string): GemAppearance => ({ gems: { lapis: { avatar: { kind: "mascot", id } } } });
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  preview.activities.length = 0;
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  URL.createObjectURL = () => "blob:poster";
  URL.revokeObjectURL = () => {};
  Element.prototype.scrollIntoView = () => {};
  element = document.createElement("div");
  document.body.append(element);
  root = createRoot(element);
  const items = structuredClone(catalog);
  const walker = items.items.find((item) => item.id === clay.id)!;
  walker.visual = clay.visual as typeof walker.visual;
  items.items.push({ ...structuredClone(walker), ...puddle, source: "local", revision: walker.revision } as typeof walker);
  items.items.push({ ...structuredClone(walker), id: "local.idle-only", label: "Idle Only", visual: { ...walker.visual, activities: { idle: walker.visual.activities.idle } } } as typeof walker);
  const clip = walker.visual.activities.idle;
  const examples = {
    "local.working-only": { idle: clip, working: clip },
    "local.working-typing": { idle: clip, working: clip, typing: clip },
    "local.reading": { idle: clip, reading: clip },
    "local.all-working": { idle: clip, working: clip, typing: clip, reading: clip, searching: clip, messaging: clip, tasking: clip },
  };
  for (const [id, activities] of Object.entries(examples)) {
    items.items.push({ ...structuredClone(walker), id, label: id, visual: { ...walker.visual, activities } } as typeof walker);
  }
  manifests = { [clay.id]: clay.visual.activities, [puddle.id]: puddle.visual.activities, ...examples };
  api = { getGemAppearance: vi.fn().mockResolvedValue({}), getMascotCatalog: vi.fn().mockResolvedValue(items), getMascotAsset: vi.fn().mockResolvedValue(new Blob(["x"])) } as unknown as EngineApi;
});
afterEach(async () => { await act(async () => root.unmount()); element.remove(); vi.unstubAllGlobals(); });
async function mount(appearance: GemAppearance = {}) {
  vi.mocked(api.getGemAppearance).mockResolvedValue(appearance);
  const tree = (child: React.ReactNode) => <TooltipProvider><AvatarImageProvider api={api}><GemAppearanceProvider api={api}>{child}</GemAppearanceProvider></AvatarImageProvider></TooltipProvider>;
  await act(async () => root.render(tree(null)));
  await act(async () => {});
  await act(async () => root.render(tree(<AgentAppearance agents={[agent]} focus={{ gem: "lapis" }} onDone={() => {}} />)));
  await act(async () => {});
}
const row = () => document.querySelector('[role="radiogroup"][aria-label="Preview activity"]');
const labels = () => [...(row()?.querySelectorAll('[role="radio"]') ?? [])].map((node) => node.textContent);
async function click(node: Element | undefined | null) {
  expect(node).toBeTruthy();
  await act(async () => { (node as HTMLElement).click(); });
}
it("shows Clay Walker's mapped activities in order", async () => {
  await mount(picked(clay.id));
  expect(labels()).toEqual(["Idle", "Thinking", "Working", "Speaking", "Error", "Offline"]);
});
it("shows Puddle's mapped activities in order", async () => {
  await mount(picked(puddle.id));
  expect(labels()).toEqual(["Idle", "Thinking", "Speaking", "Error"]);
});
it("hides the row when only idle is mapped", async () => {
  await mount(picked("local.idle-only"));
  expect(row()).toBeNull();
});
it("sends typing to the preview when Working is selected", async () => {
  await mount(picked(clay.id));
  await click([...document.querySelectorAll('[role="radio"]')].find((node) => node.textContent === "Working"));
  expect(preview.activities.at(-1)).toBe("typing");
});
it("returns to idle when switching from a dancing gem to Clay Walker", async () => {
  await mount();
  await click([...document.querySelectorAll('[role="radio"]')].find((node) => node.textContent === "Dance"));
  expect(preview.activities.at(-1)).toBe("dance");
  const avatarTab = [...document.querySelectorAll('[role="tab"]')].find((node) => node.textContent === "Avatar");
  await act(async () => { avatarTab!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 })); });
  await click([...document.querySelectorAll('button[aria-pressed]')].find((node) => node.textContent === "Clay Walker"));
  expect(preview.activities.at(-1)).toBe("idle");
  expect(row()?.querySelector('[aria-checked="true"]')?.textContent).toBe("Idle");
});
it("returns to idle when switching from a typing gem to Clay Walker", async () => {
  await mount();
  await click([...row()!.querySelectorAll('[role="radio"]')].find((node) => node.textContent === "Typing"));
  const avatarTab = [...document.querySelectorAll('[role="tab"]')].find((node) => node.textContent === "Avatar");
  await act(async () => { avatarTab!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 })); });
  await click([...document.querySelectorAll('button[aria-pressed]')].find((node) => node.textContent === "Clay Walker"));
  expect(row()?.querySelector('[aria-checked="true"]')?.textContent).toBe("Idle");
  expect(preview.activities.at(-1)).toBe("idle");
});
it("keeps Working selected when switching to a character that also maps typing", async () => {
  await mount(picked("local.working-only"));
  await click([...row()!.querySelectorAll('[role="radio"]')].find((node) => node.textContent === "Working"));
  const avatarTab = [...document.querySelectorAll('[role="tab"]')].find((node) => node.textContent === "Avatar");
  await act(async () => { avatarTab!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 })); });
  await click([...document.querySelectorAll('button[aria-pressed]')].find((node) => node.textContent === "local.working-typing"));
  expect(row()?.querySelector('[aria-checked="true"]')?.textContent).toBe("Working");
  expect(resolveActivity(manifests["local.working-typing"], preview.activities.at(-1) as MascotActivity)).toBe("working");
});
it("keeps the gem activity row unchanged", async () => {
  await mount();
  expect(labels()).toEqual(["Idle", "Thinking", "Typing", "Speaking", "Dance", "Error", "Dreaming"]);
  expect(document.body.textContent).toContain("Random Look");
});
it("previews working and typing as distinct mapped activities", async () => {
  await mount(picked("local.working-typing"));
  expect(labels()).toEqual(["Idle", "Working", "Typing"]);
  await click([...row()!.querySelectorAll('[role="radio"]')].find((node) => node.textContent === "Working"));
  expect(resolveActivity(manifests["local.working-typing"], preview.activities.at(-1) as MascotActivity)).toBe("working");
  await click([...row()!.querySelectorAll('[role="radio"]')].find((node) => node.textContent === "Typing"));
  expect(preview.activities.at(-1)).toBe("typing");
});
it("shows reading when it is the only mapped activity besides idle", async () => {
  await mount(picked("local.reading"));
  expect(labels()).toEqual(["Idle", "Reading"]);
});
it("hides unreachable working when every working-family activity is mapped", async () => {
  await mount(picked("local.all-working"));
  expect(labels()).toEqual(["Idle", "Typing", "Reading", "Searching", "Messaging", "Tasking"]);
});
it.each([clay.id, puddle.id, "local.working-typing", "local.reading", "local.all-working"])("each %s button resolves to its own activity", async (id) => {
  await mount(picked(id));
  const buttons = [...row()!.querySelectorAll('[role="radio"]')];
  expect(buttons.length).toBeGreaterThan(1);
  for (const button of buttons) {
    await click(button);
    expect(resolveActivity(manifests[id], preview.activities.at(-1) as MascotActivity)).toBe(button.textContent!.toLowerCase());
  }
});
