// Clean-room review round 4, on e501afa12.
import { readFile } from "node:fs/promises";
import { describe, expect, it, vi } from "vitest";
import { AnimationClip, AnimationMixer, LoopOnce, Scene } from "three";
import * as frames2d from "../src/components/mascots/frames2d";
import type { Frames2DActivity } from "../src/components/mascots/types";

const parses = vi.hoisted(() => [] as Array<(value: unknown) => void>);
vi.mock("three/addons/loaders/GLTFLoader.js", () => ({
  GLTFLoader: class { parse(_bytes: unknown, _path: unknown, resolve: (value: unknown) => void) { parses.push(resolve); } },
}));
const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };

describe("mascot round 4 regressions", () => {
  it("a frame's anchors come from its sequence, not from which frames were drawn", () => {
    const sequence: Frames2DActivity = {
      loop: true,
      frames: [
        { durationMs: 100, shapes: [] },
        { durationMs: 33, shapes: [], anchors: { head: [0.8, 0.5, 0, 1] } },
        { durationMs: 100, shapes: [] },
      ],
    };
    const defaults = { head: [0.5, 0.5, 0, 1] as [number, number, number, number] };
    // Frame 1 was skipped; frame 2 still holds the anchor frame 1 set.
    expect(frames2d.anchorsAt(defaults, sequence, 2).head).toEqual([0.8, 0.5, 0, 1]);
    expect(frames2d.anchorsAt(defaults, sequence, 0).head).toEqual([0.5, 0.5, 0, 1]);
  });

  it("entering another one-shot state that shares the clip plays it again from the start", async () => {
    const file = await readFile("../../../bundles/mascots/examples/clay-walker/body.glb");
    const bytes = file.buffer.slice(file.byteOffset, file.byteOffset + file.byteLength) as ArrayBuffer;
    vi.stubGlobal("window", Object.assign(new EventTarget(), { devicePixelRatio: 1 }));
    vi.stubGlobal("document", { createElement: () => ({ width: 1, height: 1, dataset: {}, getContext: () => null, addEventListener() {} }) });
    const { mountThreeMascot } = await import("../src/components/mascots/three-host");
    const canvas: any = { width: 50, height: 50, clientWidth: 50, clientHeight: 50, dataset: {}, getContext: () => ({ setTransform() {}, clearRect() {}, drawImage() {} }) };
    const character: any = { id: "t", revision: "1", source: "local", kind: "character", visual: { format: "gltf", frame: { center: [0, 0, 0], size: [1, 1, 1] }, activities: { idle: { clip: "Wave", loop: false }, thinking: { clip: "Wave", loop: false } } } };
    const clipAction = vi.spyOn(AnimationMixer.prototype, "clipAction");
    const pending = mountThreeMascot(canvas, character, undefined, "idle", async () => bytes, 0, { render() {} });
    await flush();
    parses.shift()!({ scene: new Scene(), animations: [new AnimationClip("Wave", 1, [])] });
    const instance = (await pending)!;
    const action = clipAction.mock.results[0]!.value;
    for (let i = 0; i < 12; i++) instance.draw(i, 0.1);
    expect(action.loop).toBe(LoopOnce);
    expect(action.paused).toBe(true);
    instance.updateActivity("thinking", 2000);
    expect(action.paused).toBe(false);
    expect(action.time).toBeCloseTo(0);
    instance.dispose();
    vi.unstubAllGlobals();
  });
});
