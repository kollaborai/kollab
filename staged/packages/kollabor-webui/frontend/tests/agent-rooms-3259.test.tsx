// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DockAgent } from "@/components/shell/AgentDock";
import { useMascotHop } from "@/components/shell/mascot-hop";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const roots: Root[] = [];
afterEach(() => {
  act(() => roots.splice(0).forEach((root) => root.unmount()));
  document.body.innerHTML = "";
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

type AvatarProps = { gem: string; spot?: string; size?: number; maxScale?: number; animationPriority?: string };
function TestAvatar({ gem, spot }: AvatarProps) {
  return <span data-mascot-spot={spot} data-gem={gem} />;
}

function mountHop() {
  const avatar = createElement(TestAvatar, { gem: "jade", spot: "sidebar" }) as unknown as DockAgent["avatar"];
  const agent = {
    key: "jade", name: "Jade", location: "/studio", avatar, activity: "Idle",
    open: async () => true, hide: () => {},
  } satisfies DockAgent;
  function Probe() {
    const { prepare, overlay } = useMascotHop();
    return <><button type="button" onClick={(event) => prepare(event.currentTarget, agent, true)?.()}>
      <span data-mascot-spot="sidebar" />
    </button>{overlay}</>;
  }
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  roots.push(root);
  act(() => root.render(<Probe />));
  const button = container.querySelector("button")!;
  const spot = button.querySelector("[data-mascot-spot]")!;
  Object.defineProperty(spot, "getBoundingClientRect", {
    value: () => ({ x: 20, y: 40, top: 40, left: 20, right: 60, bottom: 80, width: 40, height: 40, toJSON: () => ({}) }),
  });
  Object.defineProperty(button, "animate", {
    value: vi.fn(() => ({ onfinish: null, cancel: vi.fn() } as unknown as Animation)),
  });
  return { button };
}

describe("room startup and mascot handoff", () => {
  it("keeps the handoff alive while the new thread waits for its first snapshot", () => {
    let now = 0;
    let nextFrame = 0;
    const frames = new Map<number, FrameRequestCallback>();
    vi.spyOn(performance, "now").mockImplementation(() => now);
    vi.stubGlobal("matchMedia", vi.fn(() => ({ matches: false } as MediaQueryList)));
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      const id = ++nextFrame;
      frames.set(id, callback);
      return id;
    });
    vi.stubGlobal("cancelAnimationFrame", (id: number) => { frames.delete(id); });

    const { button } = mountHop();
    act(() => button.click());
    const step = () => {
      const [id, callback] = [...frames.entries()][0]!;
      frames.delete(id);
      act(() => callback(now));
    };
    step();
    step();
    now = 1500;
    step();

    expect(document.querySelector(".dock-jump")).not.toBeNull();
  });

  it("loads room chat and sidebar controls only through room-specific lazy imports", () => {
    const app = readFileSync(resolve(process.cwd(), "src/App.tsx"), "utf8");
    const sidebar = readFileSync(resolve(process.cwd(), "src/components/shell/AppSidebar.tsx"), "utf8");

    expect(app).not.toMatch(/^import\s+\{\s*RoomChat\s*\}\s+from/m);
    expect(app).toMatch(/lazy\(\(\)\s*=>\s*import\("\.\/components\/shell\/AgentRooms"\)/);
    expect(sidebar).not.toMatch(/^import\s+\{\s*RoomList\s*,\s*NewRoom\s*\}\s+from/m);
    expect(sidebar).toMatch(/lazy\(\(\)\s*=>\s*import\("\.\/AgentRooms"\)/);
    expect(sidebar).toMatch(/rooms\.length\s*>\s*0/);
  });
});
