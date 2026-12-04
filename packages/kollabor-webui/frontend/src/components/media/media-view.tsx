import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FC,
  type ReactNode,
} from "react";
import { ArrowLeft3Filled, ArrowRight2Filled, GallerySlashFilled, GalleryFilled, CloseCircleFilled } from "@aliimam/icons";

import type { EngineApi, MediaEntry } from "@/api";
import { cn } from "@/lib/utils";

type LoadImage = (path: string) => Promise<string | null>;

const MediaImageContext = createContext<LoadImage | null>(null);

type SessionMedia = { sessionId: string; media: MediaEntry[] | null };
const SessionMediaContext = createContext<SessionMedia | null>(null);
type SessionMediaSnapshot = { api: EngineApi; sessionId: string; media: MediaEntry[] | null };

/** Loads the active session's complete image list so chat thumbnails share the Gallery viewer order. */
export function MediaSessionProvider({
  api,
  sessionId,
  children,
}: {
  api: EngineApi;
  sessionId: string;
  children: ReactNode;
}) {
  const [snapshot, setSnapshot] = useState<SessionMediaSnapshot | null>(null);
  useEffect(() => {
    let current = true;
    void api.listMedia(sessionId).then(
      (response) => {
        if (current) setSnapshot({ api, sessionId, media: response.media });
      },
      () => {
        if (current) setSnapshot({ api, sessionId, media: null });
      },
    );
    return () => {
      current = false;
    };
  }, [api, sessionId]);
  const media = snapshot?.api === api && snapshot.sessionId === sessionId ? snapshot.media : null;
  return (
    <SessionMediaContext.Provider value={{ sessionId, media }}>
      {children}
    </SessionMediaContext.Provider>
  );
}

/** All images sent in the active chat, oldest first, once the list is loaded. */
export function useSessionMedia(): MediaEntry[] | null {
  return useContext(SessionMediaContext)?.media ?? null;
}

/**
 * Fetches the images the engine serves from /media/{ref}. An <img> cannot send
 * the bearer token, so each file is fetched once with it and shown from a blob
 * (the same pattern as the roster avatars); a file that fails is remembered as
 * failed and its tile shows a placeholder.
 */
export function MediaImageProvider({ api, children }: { api: EngineApi; children: ReactNode }) {
  const cache = useRef(new Map<string, Promise<string | null>>());
  useEffect(() => {
    const files = cache.current;
    return () => {
      for (const file of files.values()) void file.then((url) => url && URL.revokeObjectURL(url));
      files.clear();
    };
  }, []);
  const load = useCallback<LoadImage>(
    (path) => {
      let file = cache.current.get(path);
      if (!file) {
        file = api
          .request(path)
          .then((response) => (response.ok ? response.blob() : Promise.reject(new Error(String(response.status)))))
          .then((blob) => URL.createObjectURL(blob))
          .catch(() => null);
        cache.current.set(path, file);
      }
      return file;
    },
    [api],
  );
  return <MediaImageContext.Provider value={load}>{children}</MediaImageContext.Provider>;
}

/** The blob URL for a media ref: undefined while loading, null when it cannot be shown. */
export function useAuthenticatedImage(path: string | null | undefined): string | null | undefined {
  const load = useContext(MediaImageContext);
  const [loaded, setLoaded] = useState<{ path: string; url: string | null } | null>(null);
  useEffect(() => {
    if (!path || !load) return;
    let current = true;
    void load(path).then((url) => {
      if (current) setLoaded({ path, url });
    });
    return () => {
      current = false;
    };
  }, [path, load]);
  if (!path) return null;
  if (!loaded || loaded.path !== path) return undefined;
  return loaded.url;
}

/** The session whose images the surrounding chat shows; undefined outside the session provider. */
export function useMediaSessionId(): string | undefined {
  return useContext(SessionMediaContext)?.sessionId;
}

/**
 * The engine path that serves one stored image. A session id scopes the read to that agent's own
 * workspace, so a legacy ref that two workspaces share cannot return the wrong picture (#1926).
 */
export function mediaImagePath(ref: string, sessionId?: string): string {
  const path = `/media/${encodeURIComponent(ref)}`;
  return sessionId ? `${path}?session_id=${encodeURIComponent(sessionId)}` : path;
}

/**
 * The blob URL for a stored media ref, loaded with the active session token. The viewer mounts above the
 * session provider, so it passes its session explicitly; both then share one path and one cached blob.
 */
export function useMediaImage(
  ref: string | null | undefined,
  sessionId?: string,
): string | null | undefined {
  const inherited = useMediaSessionId();
  return useAuthenticatedImage(ref ? mediaImagePath(ref, sessionId ?? inherited) : null);
}

/** One sent image, small: the thumbnail in a user bubble or a gallery grid. */
export const MediaThumb: FC<{
  ref_: string;
  className?: string;
  sessionId?: string;
  onOpen?: () => void;
}> = ({ ref_, className, sessionId, onOpen }) => {
  // Hook stays unconditional; useMediaImage itself null-guards empty refs.
  const url = useMediaImage(ref_, sessionId);
  // A slot with no stored ref (failed storage) renders a muted, inert
  // placeholder: no image request, no click, no viewer (#1124 P2a).
  if (!ref_) {
    return (
      <span
        className={cn(
          "bg-muted/40 text-muted-foreground/50 relative block size-20 shrink-0 overflow-hidden rounded-lg border border-dashed",
          className,
        )}
        aria-label="image unavailable"
      >
        <span className="flex size-full items-center justify-center">
          <GallerySlashFilled className="size-4" />
        </span>
      </span>
    );
  }
  const body =
    url === undefined ? (
      <span className="bg-muted/60 animate-pulse block size-full" />
    ) : url === null ? (
      <span className="text-muted-foreground/70 bg-muted/60 flex size-full items-center justify-center">
        <GalleryFilled className="size-4" />
      </span>
    ) : (
      <img src={url} alt="sent image" className="size-full object-cover" draggable={false} />
    );
  return (
    <button
      type="button"
      onClick={onOpen}
      className={cn(
        "focus-visible:ring-ring/60 relative block size-20 shrink-0 overflow-hidden rounded-lg border transition hover:opacity-90 focus-visible:outline-none focus-visible:ring-2",
        className,
      )}
      aria-label="Open image"
    >
      {body}
    </button>
  );
};

/** The stored media ref in an engine `/media/{ref}` path, or null for any other image URL. */
export function storedMediaRef(url: string): string | null {
  const match = /^\/media\/([^/?#]+)$/.exec(url);
  if (!match) return null;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return null;
  }
}

/**
 * One image part of a chat message (#1451). A picture stored by the engine is a thumbnail that opens the
 * session's viewer, as sent pictures always were; any other image shows inline, fetched with the token.
 */
export const MessageImage: FC<{ image: string }> = ({ image }) => {
  const ref = storedMediaRef(image);
  return ref ? <StoredMessageImage ref_={ref} /> : <InlineMessageImage image={image} />;
};

const StoredMessageImage: FC<{ ref_: string }> = ({ ref_ }) => {
  const openViewer = useMediaViewer();
  const sessionMedia = useSessionMedia();
  // The session list can lag a new message: add this picture so the viewer can open on it.
  const items = sessionMedia?.some((item) => item.ref === ref_)
    ? sessionMedia.filter((item) => item.ref && !item.failed)
    : [...(sessionMedia ?? []).filter((item) => item.ref && !item.failed), { ref: ref_, mime: "image/*" }];
  const index = items.findIndex((item) => item.ref === ref_);
  return (
    <MediaThumb
      ref_={ref_}
      className="my-1"
      onOpen={openViewer && index >= 0 ? () => openViewer(items, index) : undefined}
    />
  );
};

const InlineMessageImage: FC<{ image: string }> = ({ image }) => {
  const protectedPath = image.startsWith("/") ? image : null;
  const authenticated = useAuthenticatedImage(protectedPath);
  const src = protectedPath ? authenticated : image;
  return (
    <img
      src={typeof src === "string" ? src : undefined}
      alt="Message image"
      className="my-1 max-h-80 max-w-full rounded-md object-contain"
      draggable={false}
    />
  );
};

type MediaViewerState = { items: MediaEntry[]; index: number; sessionId?: string } | null;

type OpenViewer = (items: MediaEntry[], index: number, sessionId?: string) => void;

const MediaViewerContext = createContext<OpenViewer | null>(null);

/** Opens the full-size viewer; null where no provider is mounted. */
export function useMediaViewer(): OpenViewer | null {
  const open = useContext(MediaViewerContext);
  const inherited = useMediaSessionId();
  // The viewer mounts above the session provider, so each opener hands it the session it sits in.
  return useMemo<OpenViewer | null>(
    () => (open ? (items, index, sessionId) => open(items, index, sessionId ?? inherited) : null),
    [open, inherited],
  );
}

/**
 * The session's sent images, one at a time: arrows step through them in the
 * order given (oldest first), Escape or the backdrop closes. Mounts near the
 * app root so any thumbnail on any panel can open it.
 */
export function MediaViewerProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<MediaViewerState>(null);
  const open = useCallback<OpenViewer>((items, index, sessionId) => {
    if (items.length) setState({ items, index: Math.min(Math.max(index, 0), items.length - 1), sessionId });
  }, []);
  const close = useCallback(() => setState(null), []);
  const step = useCallback((delta: number) => {
    setState((current) => {
      if (!current) return current;
      const index = current.index + delta;
      if (index < 0 || index >= current.items.length) return current;
      return { ...current, index };
    });
  }, []);

  useEffect(() => {
    if (!state) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
      else if (event.key === "ArrowLeft") step(-1);
      else if (event.key === "ArrowRight") step(1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state, close, step]);

  const value = useMemo(() => open, [open]);
  const items = state?.items ?? null;
  const index = state?.index ?? 0;
  const current = items ? items[index] : null;
  return (
    <MediaViewerContext.Provider value={value}>
      {children}
      {current && items ? (
        <div
          className="safe-top fixed inset-0 z-[80] flex items-center justify-center bg-black/80 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Sent image"
          onClick={close}
        >
          <div className="relative flex max-h-full max-w-full flex-col items-center gap-3" onClick={(e) => e.stopPropagation()}>
            <ViewerImage ref_={current.ref} sessionId={state?.sessionId} />
            <div className="text-muted-foreground/80 flex items-center gap-4 text-sm">
              {items.length > 1 ? (
                <button
                  type="button"
                  onClick={() => step(-1)}
                  disabled={index === 0}
                  className="text-foreground/90 hover:bg-white/10 disabled:opacity-30 rounded-full p-1"
                  aria-label="Older image"
                >
                  <ArrowLeft3Filled className="size-6" />
                </button>
              ) : null}
              <span>
                {index + 1} / {items.length}
              </span>
              {items.length > 1 ? (
                <button
                  type="button"
                  onClick={() => step(1)}
                  disabled={index === items.length - 1}
                  className="text-foreground/90 hover:bg-white/10 disabled:opacity-30 rounded-full p-1"
                  aria-label="Newer image"
                >
                  <ArrowRight2Filled className="size-6" />
                </button>
              ) : null}
            </div>
            <button
              type="button"
              onClick={close}
              className="text-foreground/90 hover:bg-white/10 absolute -top-2 end-0 translate-y-[-100%] rounded-full p-1"
              aria-label="Close"
            >
              <CloseCircleFilled className="size-6" />
            </button>
          </div>
        </div>
      ) : null}
    </MediaViewerContext.Provider>
  );
}

const ViewerImage: FC<{ ref_: string; sessionId?: string }> = ({ ref_, sessionId }) => {
  const url = useMediaImage(ref_, sessionId);
  return url ? (
    <img src={url} alt="sent image" className="max-h-[80vh] max-w-full rounded-lg object-contain" draggable={false} />
  ) : (
    <div className="bg-muted/40 flex size-64 items-center justify-center rounded-lg">
      <span className="text-muted-foreground/70 animate-pulse text-sm">Loading…</span>
    </div>
  );
};
