// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { loader } from "@monaco-editor/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const gone = vi.hoisted(() => [] as string[]);
// The real React wrapper on a small Monaco that writes down what is disposed, and what still used it then.
vi.mock("@/components/code/monaco-setup", () => ({}));

import { EditorPane } from "@/components/code/editor-pane";
import { useEditorStore } from "@/components/code/editor-store";

vi.setConfig({ testTimeout: 120_000, hookTimeout: 120_000 }); // they only end a hang
const event = () => ({ dispose() {} });
const fakeEditor = (extra: object = {}) => ({
  dispose() {}, getModel: () => null, setModel() {}, updateOptions() {}, getOption: () => true, getValue: () => "", setValue() {},
  onDidChangeModelContent: event, onDidChangeCursorPosition: event, onDidChangeCursorSelection: event, onDidDispose: event, addCommand() {}, addAction: event,
  layout() {}, focus() {}, saveViewState: () => null, restoreViewState() {}, revealLine() {}, getPosition: () => null, ...extra,
});
let texts = 0;
let shown: { original: unknown; modified: unknown } | null = null;
const monaco = {
  editor: {
    EditorOption: { readOnly: 1 },
    defineTheme() {}, setTheme() {}, setModelLanguage() {}, getModel: () => null, onDidChangeMarkers: event,
    createModel: () => {
      const name = `text ${++texts}`;
      const text = {
        dispose: () => gone.push(shown?.original === text || shown?.modified === text ? `${name}, still shown` : name),
        setValue() {}, getValue: () => "",
      };
      return text;
    },
    create: () => fakeEditor(),
    createDiffEditor: () => {
      const side = fakeEditor();
      return fakeEditor({
        dispose: () => gone.push(shown ? "editor, still showing" : "editor"),
        setModel: (next: typeof shown) => { shown = next; }, getModel: () => shown, getOriginalEditor: () => side, getModifiedEditor: () => side,
      });
    },
  },
  languages: { typescript: undefined },
  Uri: { parse: (path: string) => path },
  KeyMod: {}, KeyCode: {},
};

let host: HTMLDivElement;
let root: Root;
beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  gone.length = 0;
  texts = 0;
  shown = null;
  loader.config({ monaco: monaco as never });
  HTMLCanvasElement.prototype.getContext = (() => null) as never;
  useEditorStore.setState({
    fileCache: new Map(), panes: [{ id: "pane", openPaths: [], activePath: null }], activePaneId: "pane", splitTree: { type: "leaf", paneId: "pane" },
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  useEditorStore.getState().openDiffFile("pane", "/work/a.ts", "a.ts", ".ts", "new", "old");
  await act(async () => {
    root.render(<EditorPane paneId="pane" rootPath="/work" showFilePicker={false} onOpenFiles={() => {}} />);
  });
  await vi.waitFor(() => expect(shown).not.toBeNull(), { timeout: 60_000 });
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

const expectCleanEnd = async () => {
  await vi.waitFor(() => expect(gone).toHaveLength(3), { timeout: 60_000 });
  expect([...gone].sort()).toEqual(["editor", "text 1", "text 2"]);
};

it("takes a diff's two texts out of the editor before they go, when its page is left (#3356)", async () => {
  await act(async () => root.render(null));
  await expectCleanEnd();
});

it("does so when the tab is closed", async () => {
  await act(async () => useEditorStore.getState().closeFile("pane", "/work/a.ts"));
  await expectCleanEnd();
});

it("does so when another file is opened", async () => {
  await act(async () => useEditorStore.getState().openFile("pane", "/work/b.ts", "b.ts", ".ts", "text"));
  await expectCleanEnd();
});
