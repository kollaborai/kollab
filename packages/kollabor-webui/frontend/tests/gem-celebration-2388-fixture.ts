import { DANCE } from "../src/components/gems/gem-animation";
import { gemEngine } from "../src/components/gems/gem-engine";

const canvas = document.querySelector("canvas")!;
const props = { size: 200, gem: "amethyst", state: "idle", live: true, routine: 1 };
if (!gemEngine.mount(canvas, { ...props, activity: "thinking" })) throw new Error("WebGL unavailable");
const engine = gemEngine as any;
const avatar = engine.byCanvas.get(canvas);
(window as any).startCelebration = () => {
  avatar.busySince = performance.now() / 1000 - 3;
  gemEngine.update(canvas, { ...props, activity: "idle" });
  gemEngine.update(canvas, { ...props, activity: "typing" });
};
(window as any).celebration = () => {
  const t = performance.now() / 1000;
  return {
    activity: avatar.activity,
    shown: engine.shownActivity(avatar, t),
    play: avatar.play?.r.id,
    elapsed: t - avatar.danceAt,
    duration: DANCE,
    ready: avatar.lastRender > 0,
  };
};
