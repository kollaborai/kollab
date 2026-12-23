export type DockDrop =
  | { kind: "room"; key: string }
  | { kind: "pin"; before?: string | null }; // Header = primary, null = after the last pin.

export type DockHit = { target: HTMLElement; drop: DockDrop };

/** The middle of a portrait pairs agents. Leave the edges free for sorting. */
function overFace(rect: DOMRect, x: number, y: number) {
  const dx = (x - rect.left) / rect.width - .5;
  const dy = (y - rect.top) / rect.height - .5;
  return Math.hypot(dx, dy) <= .3;
}

/** Pangea handles the lift, clone, cancellation and list ordering. For the 2D
 * shelf, move one empty cell through the grid without remounting any avatars. */
export function pinPlacement(sidebar: Element, key: string, canPair: boolean) {
  const grid = sidebar.querySelector<HTMLElement>(".dock-grid");
  const shelf = grid?.closest<HTMLElement>("[data-pin-shelf]");
  const pins = Array.from(grid?.querySelectorAll<HTMLElement>("[data-pin=true]") ?? []);
  const source = pins.findIndex((pin) => pin.dataset.dockKey === key);
  const others = pins.filter((_, i) => i !== source);
  const animate = grid?.closest('[data-dock-motion=true]') && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  const moves = new Map<HTMLElement, Animation>();
  const halfGap = grid ? parseFloat(getComputedStyle(grid).rowGap) / 2 : 0;
  // Capture the slots before lift. A moving preview must never change which
  // portrait or gap the user was aiming for, even across rows or on slow frames.
  const origin = grid?.getBoundingClientRect();
  const cells = others.map((pin) => ({
    pin, slot: pin.parentElement!.getBoundingClientRect(),
    face: canPair ? pin.querySelector("[data-room-target]")?.getBoundingClientRect() : undefined,
  }));
  let gap = -1;

  function move(next: number) {
    if (!grid || next === gap) return;
    gap = next;
    const previous = animate ? others.map((pin) => pin.getBoundingClientRect()) : [];
    for (const animation of moves.values()) animation.cancel();
    moves.clear();
    if (gap < 0) {
      grid.style.removeProperty("--pin-gap-order");
      grid.removeAttribute("data-pin-gap");
    } else {
      // Tiles have even CSS orders. Odd orders insert before a tile, including
      // when the source is earlier in the grid and has already been lifted.
      const before = others[gap];
      grid.style.setProperty("--pin-gap-order", String(2 * (before ? pins.indexOf(before) : pins.length) - 1));
      grid.dataset.pinGap = source < 0 ? "incoming" : "moving";
    }
    // Move only the contents. Rapid changes continue from the visible position.
    previous.forEach((was, i) => {
      const pin = others[i];
      const now = pin.getBoundingClientRect();
      const x = was.x - now.x, y = was.y - now.y;
      if (x || y) moves.set(pin, pin.animate([
        { translate: x + "px " + y + "px" }, { translate: "0 0" },
      ], { duration: 185, easing: "cubic-bezier(.22,.8,.26,1)" }));
    });
  }

  function hit(x: number, y: number): DockHit | undefined {
    const element = document.elementFromPoint(x, y);
    const bounds = shelf?.getBoundingClientRect();
    const heading = shelf?.querySelector(".dock-heading")?.getBoundingClientRect();
    // Include the outer gutters even when the resize handle covers a few pixels.
    if (grid && origin && bounds && heading && x >= bounds.left && x < bounds.right && y >= heading.bottom && y <= bounds.bottom) {
      // Translate back into pre-lift coordinates as the shelf scrolls.
      const rect = grid.getBoundingClientRect();
      const px = x + origin.left - rect.left, py = y + origin.top - rect.top;
      let index = cells.length;
      for (const [i, { pin, slot, face }] of cells.entries()) {
        if (py > slot.bottom + halfGap) continue;
        if (face && overFace(face, px, py)) {
          // If this portrait slid aside, bring it back under the pointer.
          const start = source < 0 ? pins.length : source;
          if (gap >= 0 && i >= Math.min(gap, start) && i < Math.max(gap, start)) move(-1);
          return { target: pin, drop: { kind: "room", key: pin.dataset.dockKey! } };
        }
        if (py < slot.top - halfGap || px < slot.left + slot.width / 2) {
          index = i;
          break;
        }
      }
      move(index);
      return { target: grid, drop: { kind: "pin", before: others[index]?.dataset.dockKey ?? null } };
    }
    move(-1);
    const header = element?.closest<HTMLElement>("[data-pin-shelf], [data-sidebar=header]");
    if (header) return { target: header, drop: { kind: "pin" } };
    // Pangea disables pointer events on handles until release.
    const button = element?.closest("[data-sidebar-agent-row]")?.querySelector<HTMLElement>("[data-dock-key]");
    const portrait = button?.querySelector<HTMLElement>("[data-room-target]");
    const partner = portrait?.dataset.roomTarget;
    if (canPair && button && portrait && partner && partner !== key && overFace(portrait.getBoundingClientRect(), x, y)) {
      return { target: button, drop: { kind: "room", key: partner } };
    }
  }
  return {
    grid,
    hit,
    clear() {
      grid?.style.removeProperty("--pin-gap-order");
      grid?.removeAttribute("data-pin-gap");
      for (const animation of moves.values()) animation.cancel();
    },
  };
}
