// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatStoreProvider, type ChatSnapshot, type LiveStore } from "@/chat-store";
import type { ChatRow } from "@/chat-stream";
import { WebQueuePanelMount } from "@/components/web-queue/WebQueuePanelMount";

const composer = vi.hoisted(() => ({ text: "", setText: vi.fn() }));
vi.mock("@assistant-ui/react", () => ({
  useAui: () => ({ composer: { getState: () => ({ text: composer.text }), setText: composer.setText } }),
}));
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root | undefined;
afterEach(() => {
  act(() => root?.unmount());
  root = undefined;
  document.body.innerHTML = "";
  composer.text = "";
  composer.setText.mockReset();
});
function mount(parts: ChatRow["parts"], cancel = vi.fn(async () => {})) {
  const row: ChatRow = { id: "web-a", seq: 1, kind: "input", role: "user", turn_id: null,
    status: "done", parts, created_at: "2026-11-25T00:00:00Z" };
  const snapshot: ChatSnapshot = { rows: [row], inputs: { "web-a": { id: "web-a", state: "queued", turn_id: null } },
    goalReplies: {}, running: true, connection: "live", hasEarlier: false, olderStatus: "idle" };
  const store = { subscribe: () => () => {}, getSnapshot: () => snapshot, cancel, sendNow: vi.fn() } as unknown as LiveStore;
  const container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  composer.setText.mockImplementation((text: string) => {
    composer.text = text;
    container.querySelector("textarea")!.value = text;
  });
  act(() => root!.render(<ChatStoreProvider store={store}><div className="aui-thread-viewport-footer">
    <WebQueuePanelMount /><textarea aria-label="Message input" />
  </div></ChatStoreProvider>));
  return { container, cancel };
}
const textPart = (text: string): ChatRow["parts"] => [{ type: "text", text }];
async function edit(container: HTMLElement) {
  const button = container.querySelector<HTMLButtonElement>('[aria-label="Edit queued message 1"]');
  expect(button).not.toBeNull();
  await act(async () => { button!.click(); });
}
describe("editing queued messages", () => {
  it("moves text into an empty composer and focuses the end", async () => {
    const { container, cancel } = mount(textPart("Hello 🌍"));
    const buttons = [...container.querySelectorAll("button")].map((button) => button.textContent);
    expect(buttons.indexOf("Edit")).toBeGreaterThanOrEqual(0);
    expect(buttons.indexOf("Edit")).toBeLessThan(buttons.indexOf("Remove"));
    await edit(container);
    const textarea = container.querySelector("textarea")!;
    expect(cancel).toHaveBeenCalledWith("web-a");
    expect(composer.text).toBe("Hello 🌍");
    expect(document.activeElement).toBe(textarea);
    expect(textarea.selectionStart).toBe(textarea.value.length);
    expect(textarea.selectionEnd).toBe(textarea.value.length);
  });
  it("appends to a draft without losing it", async () => {
    composer.text = "Draft";
    const { container } = mount(textPart("Queued"));
    await edit(container);
    expect(composer.text).toBe("Draft\n\nQueued");
  });
  it("does not offer edit for an image", () => {
    const { container } = mount([{ type: "text", text: "caption" }, { type: "image", url: "image" }]);
    expect(container.querySelector('[aria-label="Edit queued message 1"]')).toBeNull();
  });
  it("leaves the draft alone and shows the remove error if cancellation fails", async () => {
    composer.text = "Draft";
    const cancel = vi.fn(async () => { throw new Error("already taken"); });
    const { container } = mount(textPart("Queued"), cancel);
    await edit(container);
    expect(composer.text).toBe("Draft");
    expect(composer.setText).not.toHaveBeenCalled();
    expect(container.textContent).toContain("Could not update the queue. Try again.");
  });
});
