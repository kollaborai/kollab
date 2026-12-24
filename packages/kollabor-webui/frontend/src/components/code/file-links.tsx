import {
  type ComponentProps, type ReactNode, createContext, useContext, useEffect, useMemo, useRef, useSyncExternalStore,
} from "react";
import { defaultUrlTransform } from "react-markdown";
import { useEditorStore } from "@/components/code/editor-store";
import { codeFetch, unwrapCodeData } from "@/lib/code-fetch";
import { cn } from "@/lib/utils";

/** The daemon answers at most this many names at once (RESOLVE_MAX_NAMES in kollabor/code_service/files.py). */
const BATCH = 200;
/** Names from messages that render together travel in one request. */
const GATHER_MS = 50;
const MAX_NAME = 1024;

// ":42", ":42:7", ":42-50", "#L42" and "#L42-L50" at the end of a file name
const LINE = /(?::(\d+)(?:[:-]\d+)?|#L(\d+)(?:-L?\d+)?)$/;

export type FileMention = { path: string; line?: number };

/** The file name (and line) in a piece of inline code or a link's address, or null when it cannot be one. */
export function fileMention(text: string): FileMention | null {
  if (text.includes("\n")) return null; // a code block's text ends with a line break, also when it has one line
  const trimmed = text.trim();
  const match = LINE.exec(trimmed);
  const path = (match ? trimmed.slice(0, match.index) : trimmed).replace(/^\.\//, "");
  if (!path || path.length > MAX_NAME || path.startsWith("#")) return null;
  // A colon means an address such as https: or mailto:, except in a Windows drive.
  if (path.replace(/^[A-Za-z]:(?=[\\/])/, "").includes(":")) return null;
  if (!/[./\\]|file$/i.test(path)) return null;
  return match ? { path, line: Number(match[1] ?? match[2]) } : { path };
}

/** react-markdown drops `app.ts:42` as an unknown address scheme. As `./app.ts:42` it is a plain relative path. */
export function fileUrlTransform(url: string): string {
  return defaultUrlTransform(/^[\w-]+(?:\.[\w-]+)+:\d+(?:[:-]\d+)?$/.test(url) ? `./${url}` : url);
}

type FoundFile = { root: string; path: string };

/** Which names in one chat are files, asked of the agent's daemon in batches and remembered. */
export class FileNames {
  /** null: asked, and the editor has no such file. */
  private readonly known = new Map<string, FoundFile | null>();
  private readonly wanted = new Set<string>();
  private readonly listeners = new Set<() => void>();
  private asking = false;

  constructor(private readonly sessionId: string) {}

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  get(name: string): FoundFile | null {
    return this.known.get(name) ?? null;
  }

  want(name: string): void {
    if (this.known.has(name)) return;
    this.wanted.add(name);
    void this.ask();
  }

  /** The agent may have made a file it had only named before. */
  recheckMissing(): void {
    for (const [name, file] of this.known) if (!file) this.wanted.add(name);
    void this.ask();
  }

  private async ask(): Promise<void> {
    if (this.asking) return;
    this.asking = true;
    while (this.wanted.size) {
      await new Promise((resolve) => setTimeout(resolve, GATHER_MS));
      const names = [...this.wanted].slice(0, BATCH);
      for (const name of names) this.wanted.delete(name);
      const found = await this.resolve(names);
      for (const name of names) this.known.set(name, found[name] ?? null);
      for (const listener of this.listeners) listener();
    }
    this.asking = false;
  }

  /** A refused or failed check finds nothing: the names stay plain text and are asked again after the next turn. */
  private async resolve(names: string[]): Promise<Record<string, FoundFile>> {
    try {
      const response = await codeFetch("/api/fs/resolve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ names }),
      }, { sessionId: this.sessionId, root: "" });
      if (!response.ok) return {};
      const { root, files } = unwrapCodeData<{ root: string; files: Record<string, string> }>(await response.json());
      return Object.fromEntries(Object.entries(files).map(([name, path]) => [name, { root, path }]));
    } catch {
      return {};
    }
  }
}

type FileLinks = { names: FileNames; open: (file: FoundFile, line?: number) => void };

/** Set around a chat whose agent has a folder. Without it, file names in messages stay plain text. */
export const FileLinksContext = createContext<FileLinks | null>(null);

/** The FileLinksContext value for one chat. `onShow` brings up its Code Editor view. */
export function useFileLinks({ sessionId, workspace, running, onShow }: {
  sessionId: string;
  workspace: string;
  running: boolean;
  onShow: () => void;
}): FileLinks | null {
  const show = useRef(onShow);
  show.current = onShow;
  const links = useMemo<FileLinks | null>(() => workspace ? {
    names: new FileNames(sessionId),
    open: ({ root, path }, line) => {
      useEditorStore.getState().setPendingOpen({ sessionId, root, path, line });
      show.current();
    },
  } : null, [sessionId, workspace]);
  const wasRunning = useRef(running);
  useEffect(() => {
    if (wasRunning.current && !running) links?.names.recheckMissing();
    wasRunning.current = running;
  }, [links, running]);
  return links;
}

const noSubscription = () => () => {};

/** Wraps `children` in a link that opens the file `name` in the Code Editor, or renders `otherwise` when there is none. */
export function FileLink({ name, children, otherwise = children, className }: {
  name: ReactNode;
  children: ReactNode;
  otherwise?: ReactNode;
  className?: string;
}) {
  const links = useContext(FileLinksContext);
  const mention = useMemo(() => (links && typeof name === "string" ? fileMention(name) : null), [links, name]);
  const path = mention?.path;
  const file = useSyncExternalStore(
    links?.names.subscribe ?? noSubscription,
    () => (path ? links!.names.get(path) : null),
    () => null,
  );
  useEffect(() => { if (path) links?.names.want(path); }, [links, path]);
  if (!links || !file) return otherwise;
  const open = () => links.open(file, mention?.line);
  // Not a <button>, which cannot wrap across lines like the text around it, and no href: there is no address to open.
  return (
    <a
      data-slot="file-link"
      role="link"
      tabIndex={0}
      title={`Open ${file.path} in the Code Editor`}
      className={cn(
        "text-highlight hover:text-highlight/80 decoration-highlight/40 cursor-pointer underline underline-offset-2 transition-colors",
        className,
      )}
      onClick={open}
      onKeyDown={(event) => { if (event.key === "Enter") open(); }}
    >
      {children}
    </a>
  );
}

function decoded(href: string | undefined): string | undefined {
  try {
    return href && decodeURIComponent(href);
  } catch {
    return href;
  }
}

/** A Markdown link: to the Code Editor when its address is a file the agent's folder has, else a normal link. */
export function FileAnchor({ href, children, className, ...props }: ComponentProps<"a">) {
  // Inline code inside a link never becomes a second link.
  const content = <FileLinksContext.Provider value={null}>{children}</FileLinksContext.Provider>;
  return (
    <FileLink name={decoded(href)} className={className} otherwise={<a href={href} className={className} {...props}>{content}</a>}>
      {content}
    </FileLink>
  );
}
