// @vitest-environment jsdom
// #3690: a file that is opened at a line shows that line, whatever the editor pane showed before.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { loader } from "@monaco-editor/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

// The real React wrapper on a small Monaco that writes down which editor is still there, and its line.
vi.mock("@/components/code/monaco-setup", () => ({}));
vi.mock("@/lib/code-fetch", () => ({
  codeFetch: async () => ({ ok: true, json: async () => ({ content: "text" }) }), unwrapCodeData: (raw: unknown) => raw,
}));

import { EditorPane } from "@/components/code/editor-pane";
import { useEditorStore } from "@/components/code/editor-store";
import { openWorkspaceFile } from "@/components/code/open-file";

vi.setConfig({ testTimeout: 120_000, hookTimeout: 120_000 }); // they only end a hang
const event = () => ({ dispose() {} });
type Shown = { alive: boolean; line: number };
const editors: Shown[] = [];
const makeEditor = () => {
  const shown: Shown = { alive: true, line: 1 };
  const ends: (() => void)[] = [];
  editors.push(shown);
  return {
    dispose() { shown.alive = false; ends.forEach((end) => end()); },
    onDidDispose: (end: () => void) => { ends.push(end); return event(); },
    setPosition: ({ lineNumber }: { lineNumber: number }) => { shown.line = lineNumber; },
    getModel: () => null, setModel() {}, updateOptions() {}, getOption: () => true, getValue: () => "", setValue() {},
    onDidChangeModelContent: event, onDidChangeCursorPosition: event, onDidChangeCursorSelection: event,
    revealLine() {}, revealLineInCenter() {}, saveViewState: () => null, restoreViewState() {}, layout() {}, focus() {},
  };
};
const monaco = {
  editor: {
    EditorOption: { readOnly: 1 }, defineTheme() {}, setTheme() {}, setModelLanguage() {}, getModel: () => null,
    onDidChangeMarkers: event, createModel: () => ({ dispose() {}, setValue() {}, getValue: () => "" }), create: makeEditor,
  },
  Uri: { parse: (path: string) => path },
};

let host: HTMLDivElement;
let root: Root;
beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  editors.length = 0;
  loader.config({ monaco: monaco as never });
  HTMLCanvasElement.prototype.getContext = (() => null) as never;
  useEditorStore.setState({
    fileCache: new Map(), panes: [{ id: "pane", openPaths: [], activePath: null }], activePaneId: "pane",
    splitTree: { type: "leaf", paneId: "pane" }, pendingReveal: null,
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => {
    root.render(<EditorPane paneId="pane" rootPath="/work" showFilePicker={false} onOpenFiles={() => {}} />);
  });
});
afterEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  await act(async () => root.unmount());
  host.remove();
});

/** A click on `name:line`: the file is read, and its line is set right after. React works at its own pace, as in the app. */
async function open(name: string, line?: number, meanwhile = () => {}) {
  const path = `/work/${name}`;
  const paneId = useEditorStore.getState().activePaneId;
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = false;
  const opened = openWorkspaceFile("/work", path);
  meanwhile();
  expect(await opened).toBe(true);
  if (line) useEditorStore.getState().setPendingReveal({ paneId, path, line, column: 1 });
}
const shownLine = () => editors.filter((editor) => editor.alive).map((editor) => editor.line);
const expectLine = (line: number) => vi.waitFor(() => expect(shownLine()).toEqual([line]), { timeout: 3_000 });

it("goes to the line in the first file", async () => {
  await open("a.ts", 42);
  await expectLine(42);
});

it("goes to the line in a second file", async () => {
  await open("a.ts", 42);
  await expectLine(42);
  await open("b.ts", 70);
  await expectLine(70);
});

it("goes to the line after a Markdown preview", async () => {
  await open("a.ts", 42);
  await expectLine(42);
  await open("plan.md");
  await vi.waitFor(() => expect(shownLine()).toEqual([]), { timeout: 3_000 });
  await open("b.ts", 70);
  await expectLine(70);
});

it("does not go back to an old line in a file that was opened without one", async () => {
  await open("a.ts", 42);
  await expectLine(42);
  await open("b.ts");
  await expectLine(1);
  expect(useEditorStore.getState().pendingReveal).toBeNull();
});

/** A second pane, which is the active one. */
const secondPane = () => {
  const { panes } = useEditorStore.getState();
  useEditorStore.setState({ panes: [...panes, { id: "second", openPaths: [], activePath: null }], activePaneId: "second" });
  root.render(["pane", "second"].map((id) => (
    <EditorPane key={id} paneId={id} rootPath="/work" showFilePicker={false} onOpenFiles={() => {}} />
  )));
};

it("goes to the line in the pane that opened the file, not in another pane that shows it too", async () => {
  await open("a.ts");
  await expectLine(1);
  secondPane();
  await open("a.ts", 42);
  await vi.waitFor(() => expect(shownLine().sort()).toEqual([1, 42]), { timeout: 3_000 });
});

it("goes to the line in the pane that opened the file, also when the person moves to another pane meanwhile", async () => {
  await open("a.ts");
  await expectLine(1);
  secondPane();
  await open("a.ts", 42, () => useEditorStore.setState({ activePaneId: "pane" }));
  await vi.waitFor(() => expect(shownLine()).toEqual([1, 42]), { timeout: 3_000 }); // the first pane's editor, then the second's
});
