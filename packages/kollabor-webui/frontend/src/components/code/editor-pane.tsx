import { MetaballLoader } from "@/components/ui/metaball-loader";
import { editorShortcutEnabled } from "@/components/code/editor-shortcuts";
import { editorOwner, editorOwnerEpoch } from "@/components/code/workspace-tabs";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { RefreshFilled } from "@aliimam/icons";
import Markdown from "react-markdown";
import rehypeSlug from "rehype-slug";
import remarkGfm from "remark-gfm";
import type { editor } from "monaco-editor";
import type { DiffEditorProps } from "@monaco-editor/react";
import { Button } from "@/components/ui/button";
import { EmptyEditorState } from "./empty-editor-state";
import { saveWorkspaceFile } from "@/components/code/file-save";
import { openWorkspaceFile } from "@/components/code/open-file";
import { isDiffTab, isDirty, setBufferSaveNotice, usePane, useEditorStore } from "@/components/code/editor-store";
import { getFileAccentColor } from "./file-tree";
import { StatusBar } from "./status-bar";
import { editorThemeColors } from "./editor-theme";

type MonacoReactModule = typeof import("@monaco-editor/react");

/**
 * Monaco is bundled with the app, never loaded from the CDN. Nothing loads until a pane first shows a file.
 */
let monacoReady: Promise<MonacoReactModule> | null = null;

function loadMonaco(): Promise<MonacoReactModule> {
  // monaco-setup bundles Monaco, wires its web workers and points the react loader at that copy. It must
  // finish before the first editor mounts; the floating panel does not import it any other way.
  monacoReady ??= Promise.all([import("@monaco-editor/react"), import("@/components/code/monaco-setup")]).then(
    ([reactMonaco]) => reactMonaco,
  );
  return monacoReady;
}

const MonacoEditor = lazy(() => loadMonaco().then((mod) => ({ default: mod.default })));
const MonacoDiffEditor = lazy(() => loadMonaco().then((mod) => ({ default: mod.DiffEditor })));

/**
 * A diff whose two texts are taken out of the editor before they go. The React wrapper throws them away while the
 * editor still shows them, and Monaco reports that as an error (#3356).
 */
function DiffEditor(props: DiffEditorProps) {
  const diff = useRef<editor.IStandaloneDiffEditor | null>(null);
  useEffect(() => () => {
    const texts = diff.current?.getModel();
    diff.current?.setModel(null);
    texts?.original.dispose();
    texts?.modified.dispose();
  }, []);
  return <MonacoDiffEditor {...props} onMount={(mounted) => { diff.current = mounted; }} />;
}

function PaneSpinner() {
  return (
    <div className="flex h-full items-center justify-center">
      <MetaballLoader size={16} className="text-muted-foreground" aria-hidden="true" />
    </div>
  );
}

function defineVoidTheme(monaco: typeof import("monaco-editor"), accent: string) {
  const style = getComputedStyle(document.documentElement);
  const toHex = (color: string): string => {
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d");
    if (!context) return color;
    context.fillStyle = color;
    context.fillRect(0, 0, 1, 1);
    const [r = 0, g = 0, b = 0] = context.getImageData(0, 0, 1, 1).data;
    return `#${[r, g, b].map((channel) => channel.toString(16).padStart(2, "0")).join("")}`;
  };
  const activePalette = editorThemeColors(document.documentElement.classList.contains("dark"), {
    background: toHex(style.getPropertyValue("--background").trim()),
    foreground: toHex(style.getPropertyValue("--foreground").trim()),
    added: toHex(style.getPropertyValue("--highlight").trim()),
    removed: toHex(style.getPropertyValue("--destructive").trim()),
  });
  const hexToRgb = (hex: string) => {
    const h = hex.replace('#', '');
    return {
      r: parseInt(h.substring(0, 2), 16),
      g: parseInt(h.substring(2, 4), 16),
      b: parseInt(h.substring(4, 6), 16),
    };
  };
  const rgb = hexToRgb(accent);
  const a = (alpha: number) => {
    const r = Math.round(rgb.r * alpha + 14 * (1 - alpha));
    const g = Math.round(rgb.g * alpha + 14 * (1 - alpha));
    const b = Math.round(rgb.b * alpha + 20 * (1 - alpha));
    return `#${r.toString(16).padStart(2,'0')}${g.toString(16).padStart(2,'0')}${b.toString(16).padStart(2,'0')}`;
  };

  // Monaco takes literal colors, not CSS variables, so the palette stays hex.
  monaco.editor.defineTheme("kollab-void", {
    base: activePalette.base,
    inherit: true,
    rules: activePalette.rules.map((rule) => ({ ...rule, foreground: rule.foreground.slice(1) })),
    colors: {
      ...activePalette.colors,
      "editor.selectionBackground": a(0.22),
      "editor.selectionHighlightBackground": a(0.10),
      "editor.inactiveSelectionBackground": a(0.08),
      "editorCursor.foreground": accent + "e0",
      "minimapSlider.background": accent + "18",
      "minimapSlider.hoverBackground": accent + "30",
      "minimapSlider.activeBackground": accent + "40",
      "scrollbar.shadow": "#00000000",
      "editorOverviewRuler.border": "#00000000",
      "editor.rangeHighlightBackground": a(0.04),
      "editorBracketMatch.background": a(0.12),
      "editorBracketMatch.border": accent + "30",
      "editorIndentGuide.background": "#ffffff08",
      "editorIndentGuide.activeBackground": "#ffffff15",
      "editorWidget.background": "#0a0a0a",
      "editorWidget.border": "#ffffff10",
      "input.background": "#080808",
      "input.border": "#ffffff10",
      "list.activeSelectionBackground": a(0.15),
      "list.hoverBackground": a(0.08),
    },
  });
}

const EXT_TO_LANG: Record<string, string> = {
  ".ts": "typescript",
  ".tsx": "typescriptreact",
  ".js": "javascript",
  ".jsx": "javascriptreact",
  ".mjs": "javascript",
  ".cjs": "javascript",
  ".json": "json",
  ".jsonl": "json",
  ".yaml": "yaml",
  ".yml": "yaml",
  ".sh": "shell",
  ".bash": "shell",
  ".zsh": "shell",
  ".md": "markdown",
  ".mdx": "markdown",
  ".css": "css",
  ".scss": "scss",
  ".py": "python",
  ".go": "go",
  ".rs": "rust",
  ".rb": "ruby",
  ".html": "html",
  ".svg": "xml",
  ".xml": "xml",
  ".sql": "sql",
  ".graphql": "graphql",
  ".gql": "graphql",
  ".toml": "ini",
  ".ini": "ini",
  ".conf": "ini",
  ".txt": "plaintext",
  "diff": "diff",
  ".diff": "diff",
};

/** The `error.message` of a `{ success: false, error }` body, or the fallback. */
function errorMessageOf(payload: unknown, fallback: string): string {
  if (payload && typeof payload === "object" && "error" in payload) {
    const error = payload.error;
    if (error && typeof error === "object" && "message" in error && typeof error.message === "string") {
      return error.message || fallback;
    }
  }
  return fallback;
}

function markdownTarget(href: string | undefined, filePath: string, rootPath: string): { path: string; fragment: string } | null {
  if (!href || href.startsWith("#")) return null;
  try {
    const encodedFilePath = filePath.split("/").map(encodeURIComponent).join("/");
    const target = new URL(href, `file://${encodedFilePath}`);
    if (target.protocol !== "file:" || target.host) return null;
    const path = decodeURIComponent(target.pathname);
    const root = rootPath.replace(/\/+$/, "") || "/";
    const isInWorkspace = root === "/" ? path.startsWith("/") : path.startsWith(`${root}/`);
    if (!isInWorkspace || !/\.mdx?$/i.test(path)) return null;
    return { path, fragment: target.hash.slice(1) };
  } catch {
    return null;
  }
}

function scrollToMarkdownFragment(preview: HTMLElement | null, fragment: string): void {
  if (!preview || !fragment) return;
  try {
    const id = decodeURIComponent(fragment);
    const heading = Array.from(preview.querySelectorAll<HTMLElement>("[id]")).find((element) => element.id === id);
    heading?.scrollIntoView?.({ block: "start" });
  } catch {
    // A malformed fragment cannot identify a heading.
  }
}

interface EditorPaneProps {
  paneId: string;
  rootPath: string;
  showFilePicker: boolean;
  onOpenFiles: () => void;
}

export function EditorPane({ paneId, rootPath, showFilePicker, onOpenFiles }: EditorPaneProps) {
  const { activeFile, pane } = usePane(paneId);
  const updateContent = useEditorStore((s) => s.updateContent);
  const markSaved = useEditorStore((s) => s.markSaved);
  const closeFileAction = useEditorStore((s) => s.closeFile);
  const setActiveFileAction = useEditorStore((s) => s.setActiveFile);
  const pendingReveal = useEditorStore((s) => s.pendingReveal);
  const setPendingReveal = useEditorStore((s) => s.setPendingReveal);
  const isActivePane = useEditorStore((s) => s.activePaneId === paneId);
  const editorConfig = useEditorStore((s) => s.editorConfig);

  const file = activeFile;

  const [saving, setSaving] = useState(false);
  const notice = file?.saveNotice;
  const saveStale = Boolean(notice?.stale && notice.owner === editorOwner() && notice.epoch === editorOwnerEpoch());
  const saveError = notice ? (notice.stale && !saveStale
    ? "The file changed on disk. Save again before overwriting." : notice.message) : "";
  const [cursorLine, setCursorLine] = useState(1);
  const [cursorColumn, setCursorColumn] = useState(1);
  const [selectionLength, setSelectionLength] = useState(0);
  const [mdPreview, setMdPreview] = useState(true);
  const [mountedEditor, setMountedEditor] = useState<editor.IStandaloneCodeEditor | null>(null);
  const patchDecorationIdsRef = useRef<string[]>([]);
  const monacoRef = useRef<typeof import("monaco-editor") | null>(null);
  const previewRef = useRef<HTMLDivElement>(null);
  const pendingFragment = useRef<{ path: string; fragment: string } | null>(null);

  const isMarkdown = file ? (file.ext === ".md" || file.ext === ".mdx") : false;
  const statusRight = isMarkdown ? "right-[72px]" : "right-4";

  useEffect(() => {
    const target = pendingFragment.current;
    if (!target || !file || file.loading || !mdPreview || target.path !== file.path) return;
    scrollToMarkdownFragment(previewRef.current, target.fragment);
    pendingFragment.current = null;
  }, [file, mdPreview]);

  // reset to preview mode when switching to a markdown file
  const prevPathRef = useRef<string | null>(null);
  useEffect(() => {
    if (file && file.path !== prevPathRef.current) {
      prevPathRef.current = file.path;
      const isMd = file.ext === ".md" || file.ext === ".mdx";
      setMdPreview(isMd);
    }
  }, [file]);

  const accent = file ? getFileAccentColor(file.path, rootPath) : "#64748b";

  const handleBeforeMount = useCallback((monaco: typeof import("monaco-editor")) => {
    monacoRef.current = monaco;
    defineVoidTheme(monaco, accent);
  }, [accent]);

  // re-define theme when accent changes
  useEffect(() => {
    if (monacoRef.current) {
      defineVoidTheme(monacoRef.current, accent);
    }
  }, [accent]);

  const handleSave = useCallback(async (force = false) => {
    if (!file || !isDirty(file)) return;
    if (force && (!notice?.stale || notice.owner !== editorOwner() || notice.epoch !== editorOwnerEpoch())) return;
    setBufferSaveNotice(file.path, file.bufferId, undefined);
    setSaving(true);
    const owner = editorOwner();
    const epoch = editorOwnerEpoch();
    const bufferId = file.bufferId;
    const saveRevision = file.saveRevision ?? 0;
    const result = await saveWorkspaceFile(rootPath, file.path, file.content, { force });
    const sameContext = owner === editorOwner() && epoch === editorOwnerEpoch();
    const sameBuffer = useEditorStore.getState().fileCache.get(file.path)?.bufferId === bufferId;
    if (sameBuffer) {
      if (result.ok && sameContext) {
        markSaved(file.path, file.content);
      } else if (result.ok || !result.stale || (useEditorStore.getState().fileCache.get(file.path)?.saveRevision ?? 0) === saveRevision) {
        setBufferSaveNotice(file.path, bufferId, {
          owner, epoch,
          message: result.ok ? "The save completed while the workspace changed. Check the file before retrying." : result.message,
          stale: !result.ok && result.stale,
        });
      }
    }
    setSaving(false);
  }, [file, markSaved, rootPath, notice]);

  // keyboard shortcuts
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (!editorShortcutEnabled(paneId)) return;
      const mod = e.metaKey || e.ctrlKey;

      // cmd+s save
      if (mod && e.key === "s") {
        e.preventDefault();
        handleSave();
        return;
      }

      // cmd+w close active tab
      if (mod && e.key === "w") {
        e.preventDefault();
        if (file?.path) {
          if (isDirty(file) && !window.confirm(`Discard unsaved changes to ${file.name}?`)) return;
          closeFileAction(paneId, file.path);
        }
        return;
      }

      // cmd+shift+[ previous tab
      if (mod && e.shiftKey && e.key === "[") {
        e.preventDefault();
        if (!pane) return;
        const idx = pane.openPaths.indexOf(file?.path ?? "");
        if (idx > 0) setActiveFileAction(paneId, pane.openPaths[idx - 1]);
        return;
      }

      // cmd+shift+] next tab
      if (mod && e.shiftKey && e.key === "]") {
        e.preventDefault();
        if (!pane) return;
        const idx = pane.openPaths.indexOf(file?.path ?? "");
        if (idx < pane.openPaths.length - 1) setActiveFileAction(paneId, pane.openPaths[idx + 1]);
        return;
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [handleSave, file, closeFileAction, setActiveFileAction, pane, paneId]);

  const updatePatchLineColors = useCallback(
    (editorInstance: editor.IStandaloneCodeEditor, currentFile: typeof file) => {
      const model = editorInstance.getModel();
      if (!model) return;

      const decorations: editor.IModelDeltaDecoration[] = [];
      if (currentFile?.virtual === true && (currentFile.ext === "diff" || currentFile.ext === ".diff")) {
        model.getLinesContent().forEach((line, index) => {
          if (line.startsWith("+++ ") || line.startsWith("--- ")) return;
          const lineNumber = index + 1;
          const range = {
            startLineNumber: lineNumber,
            startColumn: 1,
            endLineNumber: lineNumber,
            endColumn: model.getLineMaxColumn(lineNumber),
          };
          if (line.startsWith("+")) {
            decorations.push({ range, options: { inlineClassName: "kollab-diff-added" } });
          } else if (line.startsWith("-")) {
            decorations.push({ range, options: { inlineClassName: "kollab-diff-removed" } });
          }
        });
      }
      patchDecorationIdsRef.current = editorInstance.deltaDecorations(patchDecorationIdsRef.current, decorations);
    },
    [],
  );

  const handleEditorMount = useCallback(
    (editorInstance: editor.IStandaloneCodeEditor) => {
      // The React wrapper keeps the first `onMount` it gets, so nothing here may read the file or the line to show:
      // both can arrive while the editor still starts. The effects below apply them once it is there.
      setMountedEditor(editorInstance);
      editorInstance.onDidDispose(() => setMountedEditor((now) => (now === editorInstance ? null : now)));
      editorInstance.onDidChangeCursorPosition((e) => {
        setCursorLine(e.position.lineNumber);
        setCursorColumn(e.position.column);
      });
      editorInstance.onDidChangeCursorSelection(() => {
        const sel = editorInstance.getSelection();
        if (sel) {
          const text = editorInstance.getModel()?.getValueInRange(sel) ?? "";
          setSelectionLength(text.length);
        }
      });
    },
    [],
  );

  useEffect(() => {
    if (mountedEditor) updatePatchLineColors(mountedEditor, file);
  }, [mountedEditor, file?.content, file?.ext, file?.path, file?.virtual, updatePatchLineColors]);

  // go to the line a file was opened at, once its editor is there. Files open in the active pane, and another pane
  // can show the same one.
  useEffect(() => {
    if (!pendingReveal || !file || pendingReveal.path !== file.path) return;
    if (!mountedEditor || !isActivePane) return;

    // Measure first, then jump at once (1 = ScrollType.Immediate). A scroll that is still running is dropped when the
    // width changes, which happens while the editor opens: the cursor was on the line, and the view at line 1 (#3697).
    mountedEditor.layout();
    mountedEditor.revealLineInCenter(pendingReveal.line, 1);
    mountedEditor.setPosition({
      lineNumber: pendingReveal.line,
      column: pendingReveal.column,
    });
    setPendingReveal(null);
  }, [mountedEditor, isActivePane, file, file?.path, pendingReveal, setPendingReveal]);

  if (!file) {
    return <EmptyEditorState showFilePicker={showFilePicker} onOpenFiles={onOpenFiles} />;
  }

  if (file.loading) {
    return <PaneSpinner />;
  }

  const language = EXT_TO_LANG[file.ext] ?? "plaintext";
  const isPatch = file.virtual === true && language === "diff";

  const showMarkdownPreview = isMarkdown && mdPreview;

  return (
    <div className="flex h-full flex-col">
      <div className="relative flex-1 overflow-hidden">
        {showMarkdownPreview ? (
          <div className="h-full overflow-y-auto">
            <div ref={previewRef} className="mx-auto max-w-3xl px-8 py-8 text-sm leading-relaxed text-foreground [overflow-wrap:anywhere] [&_table]:block [&_table]:max-w-full [&_table]:overflow-x-auto [&_table]:[overflow-wrap:break-word] [&_a]:text-highlight [&_a]:underline [&_blockquote]:border-l-2 [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground [&_code]:font-mono [&_code]:text-[0.9em] [&_h1]:mb-3 [&_h1]:text-xl [&_h1]:font-semibold [&_h2]:mb-2 [&_h2]:mt-6 [&_h2]:text-lg [&_h2]:font-semibold [&_h3]:mt-4 [&_h3]:font-semibold [&_ol]:list-decimal [&_ol]:pl-5 [&_p]:my-3 [&_pre]:my-3 [&_pre]:max-w-full [&_pre]:overflow-x-auto [&_pre]:bg-muted [&_pre]:p-3 [&_ul]:list-disc [&_ul]:pl-5">
              <Markdown
                remarkPlugins={[remarkGfm]}
                rehypePlugins={[rehypeSlug]}
                components={{
                  a: ({ href, children, ...props }) => (
                    <a
                      href={href}
                      {...props}
                      onClick={(event) => {
                        if (href?.startsWith("#")) {
                          event.preventDefault();
                          pendingFragment.current = null;
                          scrollToMarkdownFragment(previewRef.current, href.slice(1));
                          return;
                        }
                        const target = markdownTarget(href, file.path, rootPath);
                        if (!target) return;
                        event.preventDefault();
                        pendingFragment.current = null;
                        if (target.path === file.path) {
                          scrollToMarkdownFragment(previewRef.current, target.fragment);
                          return;
                        }
                        const fragmentTarget = target.fragment ? target : null;
                        pendingFragment.current = fragmentTarget;
                        void openWorkspaceFile(rootPath, target.path, { paneId, pin: true }).then((opened) => {
                          if (!opened && pendingFragment.current === fragmentTarget) pendingFragment.current = null;
                        });
                      }}
                    >
                      {children}
                    </a>
                  ),
                }}
              >
                {file.content}
              </Markdown>
            </div>
          </div>
        ) : (
          <Suspense fallback={<PaneSpinner />}>
            {isDiffTab(file) ? (
              <DiffEditor
                height="100%"
                language={language}
                original={file.headContent ?? ""}
                modified={file.content}
                beforeMount={handleBeforeMount}
                theme="kollab-void"
                options={{
                  fontSize: editorConfig.fontSize,
                  fontFamily:
                    "ui-monospace, SFMono-Regular, Menlo, Monaco, monospace",
                  lineHeight: 1.6,
                  minimap: { enabled: false },
                  scrollBeyondLastLine: false,
                  padding: { top: 8, bottom: 8 },
                  smoothScrolling: true,
                  renderWhitespace: editorConfig.renderWhitespace,
                  ...(editorConfig.tabSize ? { tabSize: editorConfig.tabSize } : {}),
                  lineNumbers: editorConfig.lineNumbers,
                  overviewRulerBorder: false,
                  readOnly: true,
                  renderSideBySide: true,
                }}
              />
            ) : (
              <MonacoEditor
                height="100%"
                path={file.virtual ? undefined : file.path}
                language={language}
                value={file.content}
                onChange={(val) => updateContent(file.path, val ?? "")}
                onMount={handleEditorMount}
                beforeMount={handleBeforeMount}
                theme="kollab-void"
                options={{
                  fontSize: editorConfig.fontSize,
                  readOnly: file.virtual === true,
                  fontFamily:
                    "ui-monospace, SFMono-Regular, Menlo, Monaco, monospace",
                  lineHeight: 1.6,
                  minimap: { enabled: editorConfig.minimap, renderCharacters: false, showSlider: "always" },
                  scrollBeyondLastLine: false,
                  renderLineHighlight: "all",
                  padding: { top: 8, bottom: 8 },
                  smoothScrolling: true,
                  cursorStyle: "line-thin",
                  cursorSmoothCaretAnimation: "on",
                  cursorBlinking: "phase",
                  roundedSelection: true,
                  renderWhitespace: isPatch ? "none" : editorConfig.renderWhitespace,
                  tabSize: editorConfig.tabSize,
                  wordWrap: file.virtual && language === "diff" ? "on" : editorConfig.wordWrap,
                  lineNumbers: editorConfig.lineNumbers,
                  overviewRulerBorder: false,
                  hideCursorInOverviewRuler: true,
                }}
              />
            )}
          </Suspense>
        )}

        {/* markdown mode toggle */}
        {isMarkdown && (
          <Button
            variant="ghost"
            size="xs"
            onClick={() => setMdPreview((v) => !v)}
            className="absolute top-2 right-4 z-10 h-6 font-mono text-[10px] text-muted-foreground"
          >
            {mdPreview ? "edit" : "preview"}
          </Button>
        )}

        {/* floating save indicator - offset right when md toggle is present */}
        {isDirty(file) && !saveError && (
          <div className={`absolute top-2 z-10 flex h-6 items-center gap-1.5 font-mono text-[10px] text-muted-foreground animate-in fade-in duration-300 ${statusRight}`}>
            <span className="size-1 motion-safe:animate-pulse rounded-full bg-amber-500" />
            unsaved
          </div>
        )}
        {saving && (
          <div className={`absolute top-2 z-10 flex h-6 items-center font-mono text-[10px] text-muted-foreground ${statusRight}`}>
            saving...
          </div>
        )}
        {!saving && saveError && (
          <div className={`absolute top-2 z-10 flex min-h-6 items-center gap-3 font-mono text-[10px] text-destructive ${statusRight}`}>
            <button
              type="button"
              title={saveError}
              onClick={() => {
                if (file) setBufferSaveNotice(file.path, file.bufferId, undefined);
              }}
              className="max-w-[min(70vw,28rem)] cursor-pointer whitespace-normal text-left"
            >
              ✕ {saveStale ? "Disk changed; overwrite replaces its contents." : saveError}
            </button>
            {saveStale && (
              <button type="button" onClick={() => void handleSave(true)} className="cursor-pointer text-foreground underline">
                Overwrite
              </button>
            )}
          </div>
        )}
      </div>

      <StatusBar paneId={paneId} cursorLine={cursorLine} cursorColumn={cursorColumn} selectionLength={selectionLength} />
    </div>
  );
}
