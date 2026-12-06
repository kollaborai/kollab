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
import type { AvatarSpec, EngineApi, GemAppearance } from "@/api";
import { GemAvatar, type GemAvatarProps } from "@/components/gems/GemAvatar";
import { catalogGemMascotParts } from "./avatar-model";
import { useGemAppearance, useGemLook, useLookKey } from "@/components/gems/gem-appearance";
import { gemEngineMascotBackend } from "@/components/gems/gem-engine";
import { MascotCatalogProvider, resolveMascotSelection, useMascotCatalog } from "@/components/agents/mascot-catalog";
import { projectMascotHostSelection } from "@/components/mascots/catalog-projection";
import { mountMascotHost } from "@/components/mascots/host";
import type { MascotHostHandle } from "@/components/mascots/types";
import { cn } from "@/lib/utils";
import { imageSource, initialsOf, inkFor, isGemAvatar, mascotActivityFor, tileColor } from "./avatar-model";

export type AvatarProps = GemAvatarProps & {
  /** What the engine says the agent looks like; absent or a gem draws the 3D gem. */
  avatar?: AvatarSpec | null;
  /** The persona's name for people ("Maya Lindqvist"); its initials fill a tile with no picture. */
  displayName?: string | null;
  /** The folder whose project roster an image comes from, when it is not the engine's own. */
  folder?: string | null;
  /** Mascot animation is reserved for the active view; ordinary rows remain still. */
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
 * One agent's picture, wherever a gem shows. A gem (or no avatar) is the 3D
 * GemAvatar, unchanged. Anything else is a flat square tile on the persona's
 * color in the same layout box: a picture, an emoji, or initials. An avatar
 * picked in the studio (Properties → Avatar) replaces the roster's.
 */
export function Avatar({ avatar, displayName, folder, ...gem }: AvatarProps) {
  const lookKey = useLookKey(gem.gem, gem.where);
  const look = useGemLook(lookKey);
  const shown = look.avatar ?? avatar;
  const loadImage = useContext(AvatarImageContext);
  const appearance = useGemAppearance();
  if (loadImage && appearance?.api) {
    return (
      <CatalogAvatar
        avatar={avatar}
        displayName={displayName}
        folder={folder}
        gem={gem}
        api={appearance.api}
        lookAvatar={look.avatar}
        lookColor={look.color}
        lookHat={look.hat}
        lookKey={lookKey}
        appearance={appearance.appearance}
        preview={appearance.preview}
      />
    );
  }
  if (isGemAvatar(shown)) return <GemAvatar {...gem} />;
  if (shown.kind === "mascot") return <GemAvatar {...gem} />;
  return (
    <FlatAvatar
      avatar={shown}
      displayName={displayName}
      folder={folder ?? ""}
      {...gem}
      color={look.color ?? gem.color}
    />
  );
}

function CatalogAvatar({
  avatar,
  displayName,
  folder,
  gem,
  api,
  lookAvatar,
  lookColor,
  lookHat,
  lookKey,
  appearance,
  preview,
}: {
  avatar: AvatarSpec | null | undefined;
  displayName: string | null | undefined;
  folder: string | null | undefined;
  gem: Omit<AvatarProps, "avatar" | "displayName" | "folder">;
  api: EngineApi;
  lookAvatar: AvatarSpec | undefined;
  lookColor: readonly number[] | null | undefined;
  lookHat: string | undefined;
  lookKey: string;
  appearance: GemAppearance | null;
  preview: boolean;
}) {
  const catalog = useMascotCatalog();
  const fallback = lookAvatar ?? avatar;
  const selection = useMemo(
    () => catalog.snapshot ? resolveMascotSelection({
      snapshot: catalog.snapshot,
      appearance,
      lookKey,
      rosterAvatar: avatar,
      previewAvatar: preview ? lookAvatar : undefined,
    }) : null,
    [catalog.snapshot, appearance, lookKey, avatar, preview, lookAvatar],
  );
  if (!catalog.snapshot || !selection) {
    if (isGemAvatar(fallback) || fallback?.kind === "mascot") return <GemAvatar {...gem} />;
    return <FlatAvatar avatar={fallback} displayName={displayName} folder={folder ?? ""} {...gem} color={lookColor ?? gem.color} />;
  }
  if (isGemAvatar(selection.avatar)) {
    const mascotParts = catalogGemMascotParts(selection, gem.mascotParts, gem.hat ?? lookHat);
    return <GemAvatar {...gem} mascotParts={mascotParts} />;
  }
  if (selection.avatar.kind !== "mascot") {
    return <FlatAvatar avatar={selection.avatar} displayName={displayName} folder={folder ?? ""} {...gem} color={lookColor ?? gem.color} />;
  }
  return (
    <MascotAvatar
      key={`${selection.catalogRevision}:${selection.avatar.id}:${Object.entries(selection.parts).map(([slot, part]) => `${slot}=${part.status === "selected" ? part.id : part.status}`).join(",")}`}
      selection={selection}
      api={api}
      snapshot={catalog.snapshot}
      size={gem.size ?? 32}
      label={gem.label}
      displayName={displayName}
      live={gem.live}
      animationPriority={gem.animationPriority}
      state={gem.state}
      activity={gem.activity}
      color={lookColor ?? gem.color}
      className={gem.className}
    />
  );
}

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true);
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return reduced;
}

function MascotAvatar({
  selection,
  api,
  snapshot,
  size,
  label,
  displayName,
  live,
  animationPriority,
  state,
  activity,
  color,
  className,
}: {
  selection: ReturnType<typeof resolveMascotSelection>;
  api: EngineApi;
  snapshot: NonNullable<ReturnType<typeof useMascotCatalog>["snapshot"]>;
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
  const projected = useMemo(
    () => projectMascotHostSelection(api, snapshot, selection, {
      activity: mascotActivityFor(state, live, activity),
      viewport: { width: size, height: size, devicePixelRatio: typeof window === "undefined" ? 1 : Math.min(window.devicePixelRatio || 1, 2) },
      presentation: {
        live: live !== false && animationPriority === "active",
        reducedMotion,
        priority: animationPriority === "active" ? 100 : 0,
      },
    }),
    [api, snapshot, selection, state, live, activity, size, reducedMotion, animationPriority],
  );
  useLayoutEffect(() => {
    if (!projected) {
      hostRef.current?.dispose();
      hostRef.current = null;
      return;
    }
    const canvas = canvasRef.current;
    if (!canvas) return;
    const pixelRatio = projected.input.viewport.devicePixelRatio ?? 1;
    const width = Math.max(1, Math.round(size * pixelRatio));
    const height = Math.max(1, Math.round(size * pixelRatio));
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    if (hostRef.current) hostRef.current.update(projected.input);
    else hostRef.current = mountMascotHost(canvas, projected.input, projected.loadAsset, gemEngineMascotBackend, (available) => setUnavailable(!available));
  }, [projected, size]);
  useLayoutEffect(() => () => {
    hostRef.current?.dispose();
    hostRef.current = null;
  }, []);
  const rem = (px: number) => `${px / 16}rem`;
  const a11y = label ? { role: "img" as const, "aria-label": label } : { "aria-hidden": true as const };
  const rgb = tileColor(color, selection.avatar.kind === "mascot" ? selection.avatar.id : "mascot");
  const fallbackStyle: CSSProperties = {
    width: rem(size * 0.8),
    height: rem(size * 0.8),
    borderRadius: rem(size * 0.8 * 0.22),
    background: `rgb(${rgb.join(",")})`,
  };
  return (
    <span {...a11y} className={cn("relative inline-flex shrink-0 items-center justify-center", live === false && "opacity-50 grayscale", className)} style={{ width: rem(size), height: rem(size) }}>
      <span aria-hidden="true" className="inline-flex shrink-0 items-center justify-center overflow-hidden leading-none font-semibold select-none" style={{ ...fallbackStyle, color: inkFor(rgb), fontSize: rem(size * 0.8 * 0.4) }}>
        {unavailable ? initialsOf(displayName ?? label, selection.avatar.kind === "mascot" ? selection.avatar.id : "") : null}
      </span>
      <canvas ref={canvasRef} aria-hidden="true" className="pointer-events-none absolute inset-0 block size-full" />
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
