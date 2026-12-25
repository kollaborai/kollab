import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { ApiError, type AvatarSpec, type EngineApi } from "@/api";
import { GemAvatar, type GemAvatarProps } from "@/components/gems/GemAvatar";
import { GEM_PAD, isPoolGem } from "@/components/gems/gem-specs";
import { useGemAppearance, useGemLook, useLookKey } from "@/components/gems/gem-appearance";
import { projectMascotHostSelection } from "@/components/mascots/catalog-projection";
import { mountMascotHost } from "@/components/mascots/host";
import type { MascotAssetLoader, MascotHostHandle, MascotRenderInput } from "@/components/mascots/types";
import { cn } from "@/lib/utils";
import { imageSource, initialsOf, inkFor, isGemAvatar, mascotActivityFor, tileColor } from "./avatar-model";
import { MascotCatalogChangedError, MascotCatalogProvider, resolveMascotSelection, useMascotCatalog, type MascotCatalogSnapshot, type ResolvedMascotSelection } from "./mascot-catalog";
import { useWheelSize } from "./use-wheel-size";

export type AvatarProps = GemAvatarProps & {
  /** What the engine says the agent looks like; absent or a gem draws the 3D gem. */
  avatar?: AvatarSpec | null;
  /** The persona's name for people ("Maya Lindqvist"); its initials fill a tile with no picture. */
  displayName?: string | null;
  /** The folder whose project roster an image comes from, when it is not the engine's own. */
  folder?: string | null;
  /** An installed character animates only where this is "active" (the open chat, Welcome, the composer); rows stay still. */
  animationPriority?: "active" | "still";
};

type LoadImage = (path: string) => Promise<string | null>;

const AvatarImageContext = createContext<LoadImage | null>(null);

/**
 * Fetches the roster image avatars the engine serves. An <img> cannot send the
 * bearer token, so each file is fetched once with it and shown from a blob; a
 * file that fails is remembered as failed and its tile keeps the initials.
 */
export function AvatarImageProvider({ api, children }: { api: EngineApi; children: ReactNode }) {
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
          .then((response) => response.blob())
          .then((blob) => URL.createObjectURL(blob))
          .catch(() => null);
        cache.current.set(path, file);
      }
      return file;
    },
    [api],
  );
  return (
    <AvatarImageContext.Provider value={load}>
      <MascotCatalogProvider api={api}>{children}</MascotCatalogProvider>
    </AvatarImageContext.Provider>
  );
}

/** The picture of an image avatar: undefined until it is in, null when it cannot be shown. */
function useAvatarPicture(avatar: AvatarSpec | null | undefined, folder: string): string | null | undefined {
  const load = useContext(AvatarImageContext);
  const source = avatar?.kind === "image" ? imageSource(avatar, folder) : null;
  const path = source && "fetch" in source ? source.fetch : null;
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
  if (!source) return null;
  if ("direct" in source) return source.direct;
  if (!load) return null;
  return loaded?.path === path ? loaded.url : undefined;
}

/**
 * A mascot: the big gem on the home screen, the welcome screen and beside the composer, and the sidebar's
 * agent rows. Hover it and scroll up to grow it (up to `maxScale`, 3x by default), down to shrink it back; each
 * `spot` keeps one size its gems share. Off the gem, and at either limit, the wheel scrolls as usual.
 */
export function MascotAvatar({ spot, maxScale, size = 32, ...props }: AvatarProps & { spot: string; maxScale?: number }) {
  const [shown, ref] = useWheelSize<HTMLSpanElement>(spot, size, maxScale);
  return (
    <span ref={ref} data-mascot-spot={spot} data-gem={props.gem} className="inline-flex shrink-0">
      <Avatar {...props} size={shown} />
    </span>
  );
}

/**
 * One agent's picture, wherever a gem shows. A gem (or no avatar) is the 3D
 * GemAvatar, unchanged. Anything else is a flat square tile on the persona's
 * color in the same layout box: a picture, an emoji, or initials. An avatar
 * picked in the studio (Properties → Avatar) replaces the roster's.
 */
export function Avatar({ avatar, displayName, folder, animationPriority, ...gem }: AvatarProps) {
  // New Session gives us its selected workspace as `folder` (also used to fetch
  // roster images); key the shared look by that folder unless the caller names
  // another location explicitly.
  const where = gem.where ?? folder;
  const lookKey = useLookKey(gem.gem, where);
  const look = useGemLook(lookKey);
  const shown = look.avatar ?? avatar;
  const color = look.color ?? gem.color ?? (isPoolGem(gem.gem) ? undefined : look.bornColor);
  if (shown?.kind === "mascot") {
    return (
      <CharacterAvatar
        lookKey={lookKey}
        roster={avatar}
        displayName={displayName}
        folder={folder}
        animationPriority={animationPriority}
        gem={{ ...gem, where }}
        color={color}
      />
    );
  }
  if (isGemAvatar(shown)) return <GemAvatar {...gem} where={where} />;
  return (
    <FlatAvatar
      avatar={shown}
      displayName={displayName}
      folder={folder ?? ""}
      {...gem}
      color={color}
    />
  );
}

/**
 * An installed character: what the saved look picked, resolved against the engine's catalog. One that is not
 * installed falls back to the roster's avatar, then the gem. It draws the figure itself, as a gem does; a still
 * poster unless this is an active view.
 */
function CharacterAvatar({
  lookKey,
  roster,
  displayName,
  folder,
  animationPriority,
  gem,
  color,
}: {
  lookKey: string;
  roster: AvatarSpec | null | undefined;
  displayName: string | null | undefined;
  folder: string | null | undefined;
  animationPriority: AvatarProps["animationPriority"];
  gem: GemAvatarProps;
  color: readonly number[] | null | undefined;
}) {
  const catalog = useMascotCatalog();
  const appearance = useGemAppearance();
  const api = appearance?.api;
  const snapshot = catalog?.snapshot ?? null;
  const selection = useMemo(
    () => (snapshot ? resolveMascotSelection({ snapshot, appearance: appearance?.appearance ?? null, lookKey, rosterAvatar: roster }) : null),
    [snapshot, appearance?.appearance, lookKey, roster],
  );
  const size = gem.size ?? 32;
  if (!selection || !api || !snapshot) {
    // Still loading: hold the box so the row does not jump. Without a catalog (dev pages) the gem shows.
    if (catalog?.loading) return <span aria-hidden="true" className={cn("inline-flex shrink-0", gem.className)} style={{ width: `${size / 16}rem`, height: `${size / 16}rem` }} />;
    return <GemAvatar {...gem} />;
  }
  if (isGemAvatar(selection.avatar)) return <GemAvatar {...gem} />;
  if (selection.avatar.kind !== "mascot") {
    return <FlatAvatar avatar={selection.avatar} displayName={displayName} folder={folder ?? ""} {...gem} color={color} />;
  }
  return (
    <CharacterCanvas
      key={`${selection.catalogRevision}:${selection.avatar.id}`}
      api={api}
      onAssetGone={catalog?.refresh}
      snapshot={snapshot}
      selection={selection}
      size={size}
      label={gem.label}
      displayName={displayName}
      live={gem.live}
      animationPriority={animationPriority}
      state={gem.state}
      activity={gem.activity}
      color={color}
      className={gem.className}
    />
  );
}

function useReducedMotion(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(() => typeof window !== "undefined" && window.matchMedia?.(query).matches === true);
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const media = window.matchMedia(query);
    const update = () => setReduced(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return reduced;
}

/** A character and its parts by id and revision: a revision names its exact files. */
function appearanceKey(appearance: MascotRenderInput["appearance"]): string {
  const parts = Object.entries(appearance.parts ?? {})
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([slot, part]) => `${slot}=${part.id}@${part.revision}`);
  return [`${appearance.character.id}@${appearance.character.revision}`, ...parts].join("|");
}

function CharacterCanvas({
  api,
  snapshot,
  selection,
  size,
  label,
  displayName,
  live,
  animationPriority,
  state,
  activity,
  color,
  className,
  onAssetGone,
}: {
  api: EngineApi;
  onAssetGone?: () => Promise<unknown>;
  snapshot: MascotCatalogSnapshot;
  selection: ResolvedMascotSelection;
  size: number;
  label?: string;
  displayName?: string | null;
  live?: boolean;
  animationPriority?: "active" | "still";
  state?: string | null;
  activity?: AvatarProps["activity"];
  color?: readonly number[] | null;
  className?: string;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const hostRef = useRef<MascotHostHandle | null>(null);
  const reducedMotion = useReducedMotion();
  const [unavailable, setUnavailable] = useState(false);
  // The host reloads the model when it is handed a new character or parts object. Keep the last ones while the same
  // revisions are picked, so an activity change or another agent's look does not reload this one.
  const lastAppearance = useRef<MascotRenderInput["appearance"] | null>(null);
  const projected = useMemo(() => {
    const next = projectMascotHostSelection(api, snapshot, selection, {
        activity: mascotActivityFor(state, live, activity),
        viewport: { width: size * GEM_PAD, height: size * GEM_PAD, devicePixelRatio: typeof window === "undefined" ? 1 : Math.min(window.devicePixelRatio || 1, 2) },
        presentation: {
          live: live !== false && animationPriority === "active",
          reducedMotion,
          priority: animationPriority === "active" ? 100 : 0,
        },
      });
    if (!next) return null;
    const last = lastAppearance.current;
    const appearance = last && appearanceKey(last) === appearanceKey(next.input.appearance) ? last : next.input.appearance;
    lastAppearance.current = appearance;
    return { ...next, input: { ...next.input, appearance } };
  }, [api, snapshot, selection, state, live, activity, size, reducedMotion, animationPriority]);
  // The host keeps the loader it was mounted with; each projection only allows its own picks, so route to the latest.
  const loadAssetRef = useRef(projected?.loadAsset);
  loadAssetRef.current = projected?.loadAsset;
  // A 404 means the engine's catalog moved on (a package was replaced): read it once more, and a new revision
  // mounts this canvas afresh under its new key. Once per mount, so an asset that is really gone cannot loop.
  const goneRef = useRef(onAssetGone);
  goneRef.current = onAssetGone;
  const refreshed = useRef(false);
  useLayoutEffect(() => {
    if (!projected) {
      hostRef.current?.dispose();
      hostRef.current = null;
      setUnavailable(true);
      return;
    }
    const canvas = canvasRef.current;
    if (!canvas) return;
    if (hostRef.current) hostRef.current.update(projected.input);
    else {
      const loadAsset: MascotAssetLoader = (manifest, role) => {
        const latest = loadAssetRef.current;
        if (!latest) return Promise.reject(new MascotCatalogChangedError());
        return latest(manifest, role).catch((error: unknown) => {
          if (error instanceof ApiError && error.status === 404 && !refreshed.current) {
            refreshed.current = true;
            void goneRef.current?.().catch(() => undefined);
          }
          throw error;
        });
      };
      hostRef.current = mountMascotHost(canvas, projected.input, loadAsset, undefined, (available) => setUnavailable(!available));
    }
  }, [projected]);
  useLayoutEffect(
    () => () => {
      hostRef.current?.dispose();
      hostRef.current = null;
    },
    [],
  );
  const rem = (px: number) => `${px / 16}rem`;
  const a11y = label ? { role: "img" as const, "aria-label": label } : { "aria-hidden": true as const };
  const name = selection.avatar.kind === "mascot" ? selection.avatar.id : "";
  const rgb = tileColor(color, name);
  const tile = size * 0.8;
  const overhang = ((GEM_PAD - 1) / 2) * size;
  return (
    <span
      {...a11y}
      className={cn("relative inline-flex shrink-0 items-center justify-center", live === false && "opacity-50 grayscale", className)}
      style={{ width: rem(size), height: rem(size) }}
    >
      {unavailable ? (
        // The character cannot draw here: its initials on a tile, like a picture that fails.
        <span
          aria-hidden="true"
          className="inline-flex shrink-0 items-center justify-center leading-none font-semibold select-none"
          style={{ width: rem(tile), height: rem(tile), borderRadius: rem(tile * 0.22), background: `rgb(${rgb.join(",")})`, color: inkFor(rgb), fontSize: rem(tile * 0.4) }}
        >
          {initialsOf(displayName ?? label, name)}
        </span>
      ) : null}
      {/* Drawn GEM_PAD times the box, overhanging it as a gem does, so a character matches the gems beside it. */}
      <canvas
        ref={canvasRef}
        aria-hidden="true"
        className="pointer-events-none absolute block"
        style={{ left: rem(-overhang), top: rem(-overhang), width: rem(size * GEM_PAD), height: rem(size * GEM_PAD) }}
      />
    </span>
  );
}

function FlatAvatar({
  avatar,
  displayName,
  folder,
  gem: name,
  color,
  size = 32,
  className,
  label,
  live,
}: Omit<AvatarProps, "avatar" | "folder"> & { avatar: AvatarSpec; folder: string }) {
  const picture = useAvatarPicture(avatar, folder);
  // A picture the browser cannot draw keeps the initials, until a different one arrives.
  const [brokenPicture, setBrokenPicture] = useState<string | null>(null);
  const rgb = tileColor(color, name || "");
  // The tile sits where the gem's body does: a little inside the layout box.
  const tile = size * 0.8;
  const rem = (px: number) => `${px / 16}rem`;
  const face: CSSProperties = {
    width: rem(tile),
    height: rem(tile),
    borderRadius: rem(tile * 0.22),
    background: `rgb(${rgb.join(",")})`,
    color: inkFor(rgb),
  };
  const a11y = label ? { role: "img", "aria-label": label } : { "aria-hidden": true };
  const showPicture = avatar.kind === "image" && picture && picture !== brokenPicture;
  return (
    <span
      {...a11y}
      className={cn("inline-flex shrink-0 items-center justify-center", live === false && "opacity-50 grayscale", className)}
      style={{ width: rem(size), height: rem(size) }}
    >
      <span
        className="inline-flex shrink-0 items-center justify-center overflow-hidden leading-none font-semibold select-none"
        style={{ ...face, fontSize: rem(avatar.kind === "emoji" ? tile * 0.56 : tile * 0.4) }}
      >
        {showPicture ? (
          <img
            src={picture}
            alt=""
            draggable={false}
            className="size-full object-cover"
            onError={() => setBrokenPicture(picture)}
          />
        ) : avatar.kind === "emoji" && avatar.value ? (
          avatar.value
        ) : (
          initialsOf(displayName, name || "")
        )}
      </span>
    </span>
  );
}
