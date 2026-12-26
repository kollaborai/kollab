// @vitest-environment jsdom
import { act, useMemo, useSyncExternalStore, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { AssistantRuntimeProvider, useExternalStoreRuntime } from "@assistant-ui/react";
import { afterEach, expect, it, vi } from "vitest";
import { toRepository } from "../src/chat-runtime";
import { ChatStoreProvider, type ChatSnapshot, type LiveStore } from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";
import { Thread } from "../src/components/assistant-ui/thread";
import { PermissionPromptDataUI, PermissionToolUI } from "../src/components/PermissionTool";
import { MediaImageProvider } from "../src/components/media/media-view";
import { PermissionCancellationProvider } from "../src/permission-cancellation";
import type { EngineApi } from "../src/api";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
}
Element.prototype.scrollTo = () => {};

const permissionRow: ChatRow = {
  id: "permission-row", seq: 1, kind: "tool", role: "assistant", turn_id: "turn-1", status: "complete",
  parts: [{ type: "tool-call", tool_call_id: "permission-1", tool_name: "request_permission", args: {
    tool_id: "shell-1", request_id: "parent-1", permission_id: "permission-1", tool_name: "terminal", source: "acp", parked: false,
  } }],
  created_at: "2026-11-25T00:00:00Z",
};

const roots: Root[] = [];
function Harness({ store, children }: { store: LiveStore; children: ReactNode }) {
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot);
  const runtime = useExternalStoreRuntime({
    messageRepository: useMemo(() => toRepository(snapshot.rows), [snapshot.rows]),
    isRunning: snapshot.running,
    onNew: async () => {},
    onCancel: async () => {},
  });
  return <AssistantRuntimeProvider runtime={runtime}><PermissionToolUI /><PermissionPromptDataUI />{children}</AssistantRuntimeProvider>;
}

afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  document.body.innerHTML = "";
});

it("keeps a pending approval alive when a new message is submitted", async () => {
  const snapshot = {
    rows: [permissionRow], inputs: {}, goalReplies: {}, running: false, connection: "live", hasEarlier: false, olderStatus: "idle",
  } as ChatSnapshot;
  const store = {
    get rows() { return snapshot.rows; }, inputs: snapshot.inputs, running: false, olderStatus: "idle", connection: "live",
    hasEarlier: false, subscribe: () => () => {}, getSnapshot: () => snapshot, start: () => {}, retry: () => {}, dispose: () => {},
    send: vi.fn(async () => {}), sendNow: vi.fn(async () => {}), cancel: vi.fn(async () => {}), stop: vi.fn(async () => {}),
    loadOlder: vi.fn(async () => {}),
  } as unknown as LiveStore;
  const api = {
    getPermissions: vi.fn(async () => ({ pending_prompts: [] })),
    cancelOwned: vi.fn(async () => ({ cancelled: true })),
  } as unknown as Pick<EngineApi, "getPermissions" | "cancelOwned">;
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  roots.push(root);
  act(() => root.render(
    <ChatStoreProvider store={store}>
      <MediaImageProvider api={{ request: async () => ({ ok: false, status: 404 }) } as unknown as EngineApi}>
        <PermissionCancellationProvider api={api} sessionId="session-1" store={store}>
          <Harness store={store}><Thread commands={[]} /></Harness>
        </PermissionCancellationProvider>
      </MediaImageProvider>
    </ChatStoreProvider>,
  ));

  const input = container.querySelector<HTMLTextAreaElement>('textarea[aria-label="Message input"]');
  expect(input).toBeTruthy();
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
    setter?.call(input, "another message");
    input?.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const send = container.querySelector<HTMLButtonElement>('button[aria-label="Send message"]');
  await act(async () => { send?.click(); await new Promise((resolve) => setTimeout(resolve, 0)); });

  expect(store.send).not.toHaveBeenCalled();
  expect(container.textContent).toContain("Answer the approval first, or tap Deny and Send.");
  expect(container.textContent).toContain("Permission required: Run Command");
}, 30_000);

it("hides the dock when the pending card is fully visible and restores it when scrolled away", async () => {
  let callback: IntersectionObserverCallback | undefined;
  const original = globalThis.IntersectionObserver;
  globalThis.IntersectionObserver = class {
    constructor(cb: IntersectionObserverCallback) { callback = cb; }
    observe() {} unobserve() {} disconnect() {}
  } as unknown as typeof IntersectionObserver;
  try {
    const snapshot = { rows: [permissionRow], inputs: {}, goalReplies: {}, running: false, connection: "live", hasEarlier: false, olderStatus: "idle" } as ChatSnapshot;
    const store = { rows: snapshot.rows, inputs: snapshot.inputs, running: false, olderStatus: "idle", connection: "live", hasEarlier: false, subscribe: () => () => {}, getSnapshot: () => snapshot, start: () => {}, retry: () => {}, dispose: () => {}, send: vi.fn(), sendNow: vi.fn(), cancel: vi.fn(), stop: vi.fn(), loadOlder: vi.fn() } as unknown as LiveStore;
    const api = { getPermissions: vi.fn(async () => ({ pending_prompts: [] })), cancelOwned: vi.fn() } as unknown as Pick<EngineApi, "getPermissions" | "cancelOwned">;
    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    roots.push(root);
    await act(async () => root.render(<ChatStoreProvider store={store}><MediaImageProvider api={{ request: async () => ({ ok: false, status: 404 }) } as unknown as EngineApi}><PermissionCancellationProvider api={api} sessionId="session-1" store={store}><Harness store={store}><Thread commands={[]} /></Harness></PermissionCancellationProvider></MediaImageProvider></ChatStoreProvider>));
    const card = container.querySelector('[data-permission-card]');
    expect(card).toBeTruthy();
    expect(callback).toBeDefined();
    act(() => callback?.([{ target: card, isIntersecting: true, intersectionRatio: 1 } as IntersectionObserverEntry], {} as IntersectionObserver));
    expect(container.querySelector('[data-slot="pending-approval-dock"]')).toBeNull();
    act(() => callback?.([{ target: card, isIntersecting: false, intersectionRatio: 0 } as IntersectionObserverEntry], {} as IntersectionObserver));
    expect(container.querySelector('[data-slot="pending-approval-dock"]')).not.toBeNull();
  } finally { globalThis.IntersectionObserver = original; }
}, 30_000);
