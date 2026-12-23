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
 * A mascot gem the pointer can resize: hover and scroll, or swipe on touch, up to grow and down to shrink. The size is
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
    const resize = (deltaY: number) => {
      const next = wheelSize(current.current, deltaY, base, maxScale);
      if (next === current.current) return false;
      current.current = next;
      try {
        globalThis.localStorage?.setItem(key, String(Math.round(next)));
      } catch {
        // A failed write should not prevent this page's mascots from resizing together.
      }
      window.dispatchEvent(new CustomEvent(SIZE_EVENT, { detail: { key, size: next } }));
      return true;
    };
    const onWheel = (event: WheelEvent) => {
      if (event.ctrlKey) return;
      if (resize(event.deltaY * (event.deltaMode === 1 ? LINE : 1))) event.preventDefault();
    };
    let touch: { id: number; x: number; y: number; active: boolean } | null = null;
    const onTouchStart = (event: TouchEvent) => {
      const finger = event.touches[0];
      touch = event.touches.length === 1 && finger
        ? { id: finger.identifier, x: finger.clientX, y: finger.clientY, active: false }
        : null;
    };
    const onTouchMove = (event: TouchEvent) => {
      if (!touch || event.touches.length !== 1 || !event.cancelable) { touch = null; return; }
      const finger = event.touches[0];
      if (!finger || finger.identifier !== touch.id) { touch = null; return; }
      const dy = finger.clientY - touch.y;
      if (!touch.active) {
        if (Math.max(Math.abs(dy), Math.abs(finger.clientX - touch.x)) < 5) return;
        if (Math.abs(finger.clientX - touch.x) >= Math.abs(dy)) { touch = null; return; }
        touch.active = true;
      }
      touch.y = finger.clientY;
      if (resize(dy)) event.preventDefault();
    };
    const onTouchEnd = () => { touch = null; };
    element.addEventListener("wheel", onWheel, { passive: false });
    element.addEventListener("touchstart", onTouchStart, { passive: true });
    element.addEventListener("touchmove", onTouchMove, { passive: false });
    element.addEventListener("touchend", onTouchEnd);
    element.addEventListener("touchcancel", onTouchEnd);
    return () => {
      element.removeEventListener("wheel", onWheel);
      element.removeEventListener("touchstart", onTouchStart);
      element.removeEventListener("touchmove", onTouchMove);
      element.removeEventListener("touchend", onTouchEnd);
      element.removeEventListener("touchcancel", onTouchEnd);
    };
  }, [element, base, maxScale, key]);
  return [Math.round(size), setElement] as const;
}
