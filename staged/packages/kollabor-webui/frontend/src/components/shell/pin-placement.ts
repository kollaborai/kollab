import { moveToRow } from "./pin-rows";

export type DockDrop =
  | { kind: "room"; key: string }
  | { kind: "pin"; rows?: string[][] }; // Dropping on the header makes the pin primary.

export type DockHit = { target: HTMLElement; drop: DockDrop };

/** The middle of a portrait pairs agents. Leave the edges free for sorting. */
function overFace(rect: DOMRect, x: number, y: number) {
  const dx = (x - rect.left) / rect.width - .5;
  const dy = (y - rect.top) / rect.height - .5;
  return Math.hypot(dx, dy) <= .3;
}

/** Pangea handles the lift, clone, cancellation and list ordering. For the 2D
 * shelf, move one empty cell through the grid without remounting any avatars. */
export function pinPlacement(sidebar: Element, key: string, canPair: boolean, rows: string[][]) {
  const grid = sidebar.querySelector<HTMLElement>(".dock-grid");
  const shelf = grid?.closest<HTMLElement>("[data-pin-shelf]");
  const pins = Array.from(grid?.querySelectorAll<HTMLElement>("[data-pin=true]") ?? []);
  const source = pins.findIndex((pin) => pin.dataset.dockKey === key);
  const others = pins.filter((_, i) => i !== source);
  const animate = grid?.closest('[data-dock-motion=true]') && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  const moves = new Map<HTMLElement, Animation>();
  // Keep the hit areas at their pre-lift positions. The live preview can
  // change both the width and the number of rows underneath the pointer.
  const origin = grid?.getBoundingClientRect();
  const originalHeight = shelf?.clientHeight ?? 0;
  const cells = pins.map((pin) => ({
    pin, slot: pin.parentElement!.getBoundingClientRect(),
    face: canPair ? pin.querySelector("[data-room-target]")?.getBoundingClientRect() : undefined,
  }));
  const visible = new Set([...pins.map((pin) => pin.dataset.dockKey!), key]);
  let preview = "";

  function move(next?: string[][]) {
    const signature = next ? JSON.stringify(next) : "";
    if (!grid || signature === preview) return;
    preview = signature;
    const previous = animate ? others.map((pin) => pin.getBoundingClientRect()) : [];
    for (const animation of moves.values()) animation.cancel();
    moves.clear();
    if (!next) {
      grid.style.removeProperty("--pin-gap-order");
      grid.removeAttribute("data-pin-gap");
      for (const pin of others) pin.parentElement?.style.removeProperty("--preview-span");
    } else {
      const sizes = new Map<string, number>();
      for (const row of next) {
        const members = row.filter((item) => visible.has(item));
        for (const item of members) sizes.set(item, members.length);
      }
      const keys = [...sizes.keys()];
      const before = keys[keys.indexOf(key) + 1];
      // The pins have even orders, leaving odd orders for a drop slot.
      const index = before ? pins.findIndex((pin) => pin.dataset.dockKey === before) : pins.length;
      grid.style.setProperty("--pin-gap-order", String(2 * index - 1));
      grid.style.setProperty("--slot-span", String(12 / (sizes.get(key) ?? 1)));
      for (const pin of others) {
        pin.parentElement?.style.setProperty("--preview-span", String(12 / (sizes.get(pin.dataset.dockKey!) ?? 1)));
      }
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
    if (grid && origin && bounds && heading && x >= bounds.left && x < bounds.right && y >= heading.bottom) {
      const rect = grid.getBoundingClientRect();
      const px = x + origin.left - rect.left, py = y + origin.top - rect.top;
      // Once the new row appears, keep it available all the way down to
      // the previewed tile. Keep the original bottom in reach after a lift.
      if (cells.length && y <= bounds.top + Math.max(originalHeight, bounds.height) + 18) {
        // The last few pixels and the gutter below a row are a deliberate
        // row break. The portrait's centre still creates a room.
        const cell = cells.find(({ slot }, i) => {
          const lastInRow = cells[i + 1]?.slot.top !== slot.top;
          return py <= slot.bottom && (px <= slot.right || lastInRow);
        }) ?? cells.at(-1)!;
        const { pin, slot, face } = cell;
        const anchor = pin.dataset.dockKey!;
        const prior = cells[cells.indexOf(cell) - 1];
        const between = prior && py < slot.top && py > cells[0].slot.top;
        const below = between || py >= slot.bottom - 9;
        if (!below && face && anchor !== key && overFace(face, px, py)) {
          move();
          return { target: pin, drop: { kind: "room", key: anchor } };
        }
        const edge = below ? "below" : px < slot.left + slot.width / 2 ? "before" : "after";
        const plan = moveToRow(rows, key, between ? prior.pin.dataset.dockKey! : anchor, edge);
        move(plan);
        return { target: grid, drop: { kind: "pin", rows: plan } };
      }
    }
    move();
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
      grid?.style.removeProperty("--slot-span");
      for (const pin of others) pin.parentElement?.style.removeProperty("--preview-span");
      for (const animation of moves.values()) animation.cancel();
    },
  };
}
