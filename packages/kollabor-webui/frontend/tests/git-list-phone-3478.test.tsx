// @vitest-environment jsdom
// #3478: on a narrow screen Git opens with its list of changes, and a tap on a file closes the list.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

vi.mock("@/lib/code-fetch", async (load) => {
  const actual = await load<typeof import("@/lib/code-fetch")>();
  return { ...actual, codeFetch: async () => new Response(JSON.stringify({ success: true, data: { default: "/w", folders: [{ path: "/w", branch: "main" }] } })) };
});
vi.mock("@/components/code/git/GitPanel", () => ({
  GitPanel: ({ onOpenDiff, onOpenFile }: { onOpenDiff: (path: string, content: string | null) => void; onOpenFile: (path: string) => void }) => (
    <>
      <button onClick={() => onOpenDiff("/w/changed.txt", "before")}>changed.txt</button>
      <button onClick={() => onOpenFile("/w/new.txt")}>new.txt</button>
    </>
  ),
}));
vi.mock("@/components/code/open-file", async (load) => ({ ...(await load<object>()), openWorkspaceDiff: vi.fn(), openWorkspaceFile: vi.fn() }));
vi.mock("@/components/code/split-container", () => ({ SplitContainer: () => null }));
vi.mock("@/components/code/quick-open", () => ({ QuickOpen: () => null, FileTypeIcon: () => null }));
vi.mock("@/components/code/file-tree", () => ({ FileTree: () => <div>file tree</div> }));
import { CodeEditorView } from "@/components/code/CodeEditorView";

it.each([true, false])("opens changes and handles selection at narrow=%s", async (narrow) => {
  vi.stubGlobal("matchMedia", () => ({ matches: narrow, addEventListener() {}, removeEventListener() {} }));
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  const render = (mode: "git" | "code") => root.render(<CodeEditorView sessionId="s1" workspace="/w" mode={mode} daemonNotice={{} as never} />);
  const toggle = () => host.querySelector<HTMLButtonElement>('[aria-label="Files sidebar"]');
  try {
    await act(async () => render("code"));
    await vi.waitFor(() => expect(host.textContent).toContain("file tree"));
    if (narrow) expect(toggle()?.getAttribute("aria-pressed")).toBe("false");
    await act(async () => render("git"));
    expect(host.textContent).toContain("changed.txt");
    if (narrow) expect(toggle()?.getAttribute("aria-pressed")).toBe("true");
    await act(async () => [...host.querySelectorAll("button")].find((button) => button.textContent === "changed.txt")!.click());
    if (narrow) expect(toggle()?.getAttribute("aria-pressed")).toBe("false");
    else expect(host.querySelector('[aria-label="Files sidebar"]')).toBeNull();
    if (narrow) await act(async () => toggle()!.click());
    await act(async () => [...host.querySelectorAll("button")].find((button) => button.textContent === "new.txt")!.click());
    if (narrow) expect(toggle()?.getAttribute("aria-pressed")).toBe("false");
    await act(async () => render("git"));
    if (narrow) await act(async () => toggle()!.click()); // the list is open when the person leaves Git
    await act(async () => render("code"));
    if (narrow) expect(toggle()?.getAttribute("aria-pressed")).toBe("false"); // the file tree does not open over the file
    await act(async () => render("git"));
    if (narrow) expect(toggle()?.getAttribute("aria-pressed")).toBe("true");
  } finally {
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
  }
});
