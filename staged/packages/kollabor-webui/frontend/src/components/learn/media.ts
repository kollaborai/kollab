import { inPhoneApp } from "../../utils/page-route.ts";

export type PhoneLearnMediaMap = Readonly<Record<string, string>>;

/** Read the reduced-motion preference; false where the environment has no matchMedia. */
export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The phone app carries Learn's pictures in its own bundle. */
export function resolveLearnMediaSource(
  source: string,
  pathname: string,
  phoneMedia: PhoneLearnMediaMap,
): string | null {
  if (!inPhoneApp(pathname)) return source;
  return phoneMedia[source] ?? null;
}
