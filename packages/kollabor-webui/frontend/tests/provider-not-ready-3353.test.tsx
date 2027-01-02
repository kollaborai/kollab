// @vitest-environment jsdom
// #3353: with no provider that can answer, home said "Ready on default" and the chat told a web user to run /setup.
import { act, useMemo, useSyncExternalStore, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { AssistantRuntimeProvider, useExternalStoreRuntime } from "@assistant-ui/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EngineApi, Profile } from "../src/api";
import { toRepository } from "../src/chat-runtime";
import { ChatStoreProvider, type ChatSnapshot, type LiveStore } from "../src/chat-store";
import type { ChatRow } from "../src/chat-stream";
import { fetchChatStreamContent, type ChatStreamContentPreviewMarker } from "../src/chat-stream-content";
import { Thread } from "../src/components/assistant-ui/thread";
import { MediaImageProvider } from "../src/components/media/media-view";
import { HomeStart } from "../src/components/shell/HomeStart";
import { PermissionCancellationProvider } from "../src/permission-cancellation";
import { beforeProviderUnavailable, providerReady } from "../src/provider-readiness";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
}
Element.prototype.scrollTo = () => {};

// The engine's own text, pinned by tests/unit/test_issue_3353_provider_unavailable_text.py.
const ENGINE_ERROR =
  "Provider for profile 'default' is unavailable. Check the profile configuration and run /setup to reinitialize it.";

let container: HTMLDivElement;
let root: Root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  document.body.innerHTML = "";
});
const button = (label: string) =>
  [...container.querySelectorAll<HTMLButtonElement>("button")].find((item) => item.textContent?.trim() === label);

describe("providerReady", () => {
  // The engine tries what a start would try; tests/test_issue_3353_provider_ready.py in kollabor-engine has the cases.
  const own = { name: "a", provider: "openai", model: "gpt" };
  const cases: Array<[string, Profile | undefined, string, boolean]> = [
    ["a provider that cannot start, whatever its key says", { ...own, api_key_set: true, ready: false }, "gpt", false],
    ["a key from an environment variable, which api_key_set leaves out", { ...own, api_key_set: false, ready: true }, "", true],
    ["no model at all: a start fails on that", { ...own, model: "", ready: true }, "", false],
    ["a Profile's model on a provider without its own", { ...own, model: "", ready: true }, "gpt", true],
    ["a harness, which has its own model", { name: "c", provider: "acp", model: "", ready: true }, "", true],
    ["a name the engine did not list", undefined, "", true],
  ];
  it.each(cases)("%s", (_label, profile, model, expected) => expect(providerReady(profile, model)).toBe(expected));
});

describe("home", () => {
  const render = (props: Partial<Parameters<typeof HomeStart>[0]> = {}) => {
    const onStart = vi.fn();
    const onAddProvider = vi.fn();
    act(() => root.render(
      <HomeStart
        error={null} busy={false} busyMessage="Connecting to kollab…" modelLabel="default" providerReady={false}
        onStart={onStart} onAddProvider={onAddProvider} {...props}
      >
        <button type="button">Guided Setup</button>
      </HomeStart>,
    ));
    return { onStart, onAddProvider };
  };

  it("offers Add Provider, not Ready, while the provider cannot answer", () => {
    const { onStart, onAddProvider } = render();
    expect(container.textContent).not.toContain("Ready on");
    expect(container.textContent).toContain("Kollab needs an AI provider before it can reply. Add one to start.");
    expect(button("Start Session")).toBeUndefined();
    expect(button("Guided Setup")).toBeDefined();
    act(() => button("Add Provider")?.click());
    expect(onAddProvider).toHaveBeenCalledOnce();
    expect(onStart).not.toHaveBeenCalled();
  });

  it("says Ready and starts a session once the provider can answer", () => {
    const { onStart } = render({ providerReady: true, modelLabel: "qwen3-32b" });
    expect(container.textContent).toContain("Ready on qwen3-32b. Start a session to begin.");
    expect(button("Add Provider")).toBeUndefined();
    act(() => button("Start Session")?.click());
    expect(onStart).toHaveBeenCalledOnce();
  });

  it("claims nothing while the chosen folder's provider is not known yet", () => {
    const { onStart } = render({ providerReady: undefined, modelLabel: "qwen3-32b" });
    expect(container.textContent).not.toContain("Ready on");
    expect(container.textContent).not.toContain("needs an AI provider");
    act(() => button("Start Session")?.click());
    expect(onStart).toHaveBeenCalledOnce(); // a start reads the folder itself (#957)
  });

  it("keeps the connecting state and a real error ahead of the provider line", () => {
    render({ busy: true });
    expect(container.textContent).toContain("Connecting to kollab…");
    expect(button("Add Provider")).toBeUndefined();
    render({ error: "The engine did not answer." });
    expect(container.textContent).toContain("The engine did not answer.");
    expect(container.textContent).not.toContain("Ready on");
  });
});

function Harness({ store, children }: { store: LiveStore; children: ReactNode }) {
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot);
  const runtime = useExternalStoreRuntime({
    messageRepository: useMemo(() => toRepository(snapshot.rows), [snapshot.rows]),
    isRunning: snapshot.running,
    onNew: async () => {},
    onCancel: async () => {},
  });
  return <AssistantRuntimeProvider runtime={runtime}>{children}</AssistantRuntimeProvider>;
}

function renderReply(text: string, status = "failed", preview?: ChatStreamContentPreviewMarker) {
  const row: ChatRow = {
    id: "reply-1", seq: 1, kind: "reply", role: "assistant", turn_id: "turn-1", status,
    parts: [{ type: "text", text, ...(preview && { chat_stream_content_preview: preview }) }], created_at: "2026-12-24T00:00:00Z",
  };
  const snapshot = {
    rows: [row], inputs: {}, goalReplies: {}, running: false, connection: "live", hasEarlier: false, olderStatus: "idle",
  } as ChatSnapshot;
  const store = {
    rows: snapshot.rows, inputs: {}, running: false, olderStatus: "idle", connection: "live", hasEarlier: false,
    subscribe: () => () => {}, getSnapshot: () => snapshot, start: () => {}, retry: () => {}, dispose: () => {},
    send: vi.fn(async () => {}), sendNow: vi.fn(async () => {}), cancel: vi.fn(async () => {}), stop: vi.fn(async () => {}),
    loadOlder: vi.fn(async () => {}),
  } as unknown as LiveStore;
  const api = {
    getPermissions: vi.fn(async () => ({ pending_prompts: [] })), cancelOwned: vi.fn(async () => ({ cancelled: true })),
  } as unknown as Pick<EngineApi, "getPermissions" | "cancelOwned">;
  const onOpenPanel = vi.fn();
  act(() => root.render(
    <ChatStoreProvider store={store}>
      <MediaImageProvider api={{ request: async () => ({ ok: false, status: 404 }) } as unknown as EngineApi}>
        <PermissionCancellationProvider api={api} sessionId="session-1" store={store}>
          <Harness store={store}><Thread commands={[]} onOpenPanel={onOpenPanel} /></Harness>
        </PermissionCancellationProvider>
      </MediaImageProvider>
    </ChatStoreProvider>,
  ));
  return onOpenPanel;
}

describe("chat", () => {
  it("shows a plain sentence and a button to Providers in place of the engine's /setup text", () => {
    const onOpenPanel = renderReply(ENGINE_ERROR);
    expect(container.textContent).toContain(
      "No AI provider is ready to reply. Add or fix one in Providers, then send your message again.",
    );
    expect(container.textContent).not.toContain("/setup");
    act(() => button("Open Providers")?.click());
    expect(onOpenPanel).toHaveBeenCalledWith({ tab: "providers" });
  }, 60_000);

  it("keeps what the model wrote before the provider went away", () => {
    renderReply(`Half an answer.\n\n${ENGINE_ERROR}`);
    expect(container.textContent).toContain("Half an answer.");
    expect(button("Open Providers")).toBeDefined();
    expect(container.textContent).not.toContain("/setup");
  }, 60_000);

  it("finds the error at the end of an answer that is too long for its row", async () => {
    // The row has the first characters only, and the page loads the whole text. Here it is loaded already.
    const content = `${"Half an answer. ".repeat(20)}\n\n${ENGINE_ERROR}`;
    const place = { row_id: "reply-1", part_index: 0, field: "text", output_type: "text", output_revision: "a".repeat(64) } as const;
    const marker = {
      ...place, kind: "chat-stream-content-preview", session_id: "session-1", preview: content.slice(0, 40),
      output_chars: content.length, output_bytes: content.length,
    } as const;
    const chunk = { ...place, content, offset: 0, next_offset: content.length, total_chars: content.length, done: true };
    await fetchChatStreamContent(marker, { getChatStreamContent: async () => chunk });
    renderReply(marker.preview, "failed", marker);
    expect(container.textContent).toContain("Half an answer. Half an answer. Half an answer. Half an answer.");
    expect(container.textContent).not.toContain("/setup");
    expect(button("Open Providers")).toBeDefined();
  }, 60_000);

  it("leaves other failures and a reply that only quotes the error alone", () => {
    renderReply("Rate limit reached. Try again in a minute.");
    expect(container.textContent).toContain("Rate limit reached.");
    expect(button("Open Providers")).toBeUndefined();
    renderReply(ENGINE_ERROR, "completed");
    expect(button("Open Providers")).toBeUndefined();
  }, 60_000);

  it("matches a profile name with an apostrophe, which the engine prints in double quotes", () => {
    expect(beforeProviderUnavailable(ENGINE_ERROR.replace("'default'", `"what's new"`))).toBe("");
    expect(beforeProviderUnavailable("Provider for profile 'x' is unavailable.")).toBeNull();
  });
});
