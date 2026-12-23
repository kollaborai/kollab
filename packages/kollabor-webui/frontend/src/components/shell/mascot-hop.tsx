import { cloneElement, useCallback, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { DockAgent } from "./AgentDock";

type Flight = { id: number; start: DOMRect; avatar: DockAgent["avatar"] };

// A session switch can replace the entire thread. Keep the jumper outside
// both panes, in the same appearance providers and shared renderer.
export function useMascotHop() {
  const [flight, setFlight] = useState<Flight>();
  const selection = useRef(0);
  const finish = useCallback(() => setFlight(undefined), []);
  function prepare(button: HTMLElement, agent: DockAgent, motion: boolean) {
    const id = ++selection.current;
    finish();
    if (!motion || agent.active || window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
      typeof button.animate !== "function") return;
    const start = button.querySelector("[data-mascot-spot]")?.getBoundingClientRect();
    if (!start?.width) return;
    return () => {
      if (id === selection.current) setFlight({ id, start, avatar: agent.avatar });
    };
  }
  return { prepare, overlay: flight && createPortal(
    <Jump key={flight.id} flight={flight} finish={finish} />, document.body,
  ) };
}

function Jump({ flight, finish }: { flight: Flight; finish: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const { start: source, avatar } = flight;
  useLayoutEffect(() => {
    const node = ref.current!;
    const until = performance.now() + 1000;
    let frame: number;
    let jump: Animation | undefined;
    let landing: HTMLElement | undefined;
    function land() {
      if (document.hidden || performance.now() > until) return finish();
      // Until the first snapshot, even an empty thread mounts a temporary bottom
      // composer. Let the thread choose its layout before measuring the landing.
      const target = document.querySelector<HTMLElement>(
        '[data-thread-ready=true] :is([data-mascot-spot=greeting],[data-mascot-spot=composer])',
      );
      const end = target?.getBoundingClientRect();
      const size = node.offsetWidth;
      if (!target || !end?.width || !size || target.dataset.gem !== avatar.props.gem) {
        frame = requestAnimationFrame(land);
        return;
      }
      node.style.left = end.x + (end.width - size) / 2 + "px";
      node.style.top = end.y + (end.height - size) / 2 + "px";
      landing = target;
      landing.dataset.dockLanding = "";
      node.dataset.jumping = target.dataset.mascotSpot;
      const finalScale = end.width / size;
      const x = source.x + source.width / 2 - (end.x + end.width / 2);
      const y = source.y + source.height / 2 - (end.y + end.height / 2);
      const lift = Math.min(138, Math.max(0, source.top - 16), 0.22 * Math.hypot(x, y));
      const scale = source.width / size;
      const frames = Array.from({ length: 19 }, (_, i) => {
        const t = i / 18;
        const arc = 4 * t * (1 - t);
        return { offset: t * 0.78,
          transform: `translate3d(${x * (1 - t)}px,${y * (1 - t) - lift * arc}px,0) rotate(${-12 * arc}deg) scale(${scale + (finalScale - scale) * t + 0.16 * arc})`,
        };
      });
      frames.push({ offset: 0.82, transform: `scale(${finalScale * 1.12}, ${finalScale * .84})` },
        { offset: 0.91, transform: `translateY(-5px) scale(${finalScale * .96}, ${finalScale * 1.06})` },
        { offset: 1, transform: `scale(${finalScale})` });
      jump = node.animate(frames, { duration: 590, easing: "cubic-bezier(.24,.38,.44,1)", fill: "both" });
      jump.onfinish = finish;
    }
    frame = requestAnimationFrame(() => { frame = requestAnimationFrame(land); });
    return () => {
      cancelAnimationFrame(frame);
      landing?.removeAttribute("data-dock-landing");
      if (jump) {
        jump.onfinish = null;
        jump.cancel();
      }
    };
  }, [avatar, source, finish]);
  return <div ref={ref} aria-hidden="true" className="dock-jump">
    {cloneElement(avatar, { spot: "jump", size: 100, maxScale: 1, animationPriority: "active" })}
  </div>;
}
