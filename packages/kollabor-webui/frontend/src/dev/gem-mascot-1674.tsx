import { useEffect, useRef } from "react";
import type { FaceFrame } from "@/components/gems/gem-face";
import { drawGemOverlayPart, type GemOverlayPart } from "@/components/gems/gem-parts";
import hamburgerExample from "../../../../../bundles/mascots/examples/hamburger-hat/local.hamburger-hat.json";

/** Renderer-only preview fixture for a one-file gem crown part; it does not mount Studio. */

export function GemMascot1674Preview() {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext("2d");
    if (!element || !context) return;
    element.width = 320;
    element.height = 200;
    context.clearRect(0, 0, element.width, element.height);
    context.fillStyle = "#4d83d6";
    context.beginPath();
    context.ellipse(160, 138, 67, 55, 0, 0, Math.PI * 2);
    context.fill();
    const frame = { activity: "idle", box: { x: 0, y: 0, s: 1 } } as unknown as FaceFrame;
    drawGemOverlayPart(context, hamburgerExample as GemOverlayPart, frame, { x: 160, y: 91, angle: -0.04, scale: 148 });
  }, []);
  return <canvas ref={canvas} aria-label="Hamburger hat renderer preview" width={320} height={200} />;
}
