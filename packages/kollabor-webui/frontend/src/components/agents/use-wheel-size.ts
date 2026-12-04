import { useEffect, useRef, useState } from "react";

/** How far a mascot can grow, as a multiple of the size it is drawn at. */
export const MASCOT_MAX_SCALE = 3;
/** Growth per pixel of wheel travel: 100 px (one mouse-wheel notch) is about 28%. */
const RATE = 0.0025;
/** A Firefox line-mode wheel step, in pixels. */
const LINE = 16;
/** Tells every mascot of a spot (the sidebar's rows share one) that its size changed. */
const SIZE_EVENT = "kollab:mascot-size";

/** The size a wheel step leaves a mascot at: up (negative deltaY) grows it, down shrinks it, within its limits. */
export function wheelSize(size: number, deltaY: number, base: number, maxScale = MASCOT_MAX_SCALE): number {
  return Math.min(base * maxScale, Math.max(base, size * Math.exp(-deltaY * RATE)));
}

/**
 * A mascot gem the pointer can resize: hover it and scroll up to grow it, down to shrink it back. The size is
 * kept per spot in localStorage, and every mascot of the spot follows it (the sidebar's rows grow together).
 * At either limit the wheel scrolls the page or list as usual, and a trackpad pinch (ctrl+wheel) stays the
 * browser's zoom. Returns the size to draw the gem at and a ref for the element the pointer hovers.
 */
export function useWheelSize<T extends HTMLElement>(spot: string, base: number, maxScale = MASCOT_MAX_SCALE) {
  const key = `kollab.mascot-size.${spot}`;
  const clamp = (value: number) => Math.min(base * maxScale, Math.max(base, value));
  const [size, setSize] = useState(() => {
    try {
      const saved = Number(globalThis.localStorage?.getItem(key));
      return saved > 0 ? clamp(saved) : base;
    } catch {
      // Storage can be denied for this browser context; keep resizing available in memory.
      return base;
    }
  });
  const [element, setElement] = useState<T | null>(null);
  const current = useRef(size);
  current.current = size;
  useEffect(() => {
    const onSize = (event: Event) => {
      const detail = (event as CustomEvent<{ key: string; size: number }>).detail;
      if (detail.key === key) setSize(clamp(detail.size));
    };
    window.addEventListener(SIZE_EVENT, onSize);
    return () => window.removeEventListener(SIZE_EVENT, onSize);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- clamp only reads base and maxScale
  }, [key, base, maxScale]);
  useEffect(() => {
    if (!element) return;
    const onWheel = (event: WheelEvent) => {
      if (event.ctrlKey) return;
      const next = wheelSize(current.current, event.deltaY * (event.deltaMode === 1 ? LINE : 1), base, maxScale);
      if (next === current.current) return;
      event.preventDefault();
      current.current = next;
      try {
        globalThis.localStorage?.setItem(key, String(Math.round(next)));
      } catch {
        // A failed write should not prevent this page's mascots from resizing together.
      }
      window.dispatchEvent(new CustomEvent(SIZE_EVENT, { detail: { key, size: next } }));
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, [element, base, maxScale, key]);
  return [Math.round(size), setElement] as const;
}
