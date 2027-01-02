// @vitest-environment jsdom
/** Focus in a text field opens the keyboard of a phone. A chat or a list that opens must leave that to the person (#3653). */
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { AssistantRuntimeProvider, ComposerPrimitive, useLocalRuntime } from "@assistant-ui/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { EngineApi, Profile } from "@/api";
import { ComposerDock } from "@/components/assistant-ui/thread";
import { ModelPicker } from "@/components/shell/ModelPicker";
import { WorkspacePicker } from "@/components/shell/WorkspacePicker";
import { TooltipProvider } from "@/components/ui/tooltip";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  document.body.replaceChildren();
});

function MessageBox() {
  const runtime = useLocalRuntime({ run: async () => ({ content: [] }) });
  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <ComposerPrimitive.Root><ComposerDock label="Message input" placeholder="Message…" attachmentsEnabled={false}>{null}</ComposerDock></ComposerPrimitive.Root>
    </AssistantRuntimeProvider>
  );
}

const folder = { name: "work", path: "/work" };
const folders = { list: async () => ({ home: folder, recent: [] }), browse: async () => ({ ...folder, parent: null, dirs: [] }) };
const model = { profile: "default", provider: "custom", model: "one", effort: "" };
const api = { listModelChoices: async () => ({ choices: [model] }) } as unknown as EngineApi;

const PLACES: [string, string, ReactNode][] = [
  ["a chat", "Message input", <MessageBox />],
  ["the model list", "Search models",
    <ModelPicker api={api} profiles={[{ name: "default", provider: "custom" } as Profile]} value={model} onPick={() => {}} />],
  ["the folder list", "Folder path", <WorkspacePicker source={folders} value="" onChange={() => {}} />],
];

describe.each([["a finger", true], ["a mouse", false]])("with %s", (_name, coarse) => {
  it.each(PLACES)("%s opens", async (_place, field, page) => {
    window.matchMedia = ((media: string) => ({
      matches: coarse && media === "(pointer: coarse)", media, onchange: null, addEventListener() {}, removeEventListener() {},
      addListener() {}, removeListener() {}, dispatchEvent: () => false,
    })) as typeof window.matchMedia;
    await act(async () => root.render(<TooltipProvider>{page}</TooltipProvider>));
    if (field !== "Message input") await act(async () => host.querySelector("button")!.click());
    const input = document.querySelector<HTMLElement>(`[aria-label="${field}"]`)!;
    expect(input).not.toBeNull();
    expect(document.activeElement === input).toBe(!coarse);
  });
});
