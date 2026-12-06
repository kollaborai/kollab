import type { FaceFrame, HatStyle } from "../gem-face.ts";

export type HatFit = {
  x: number;
  y: number;
  angle: number;
  k: number;
  squash: number;
  ears: { lx: number; ly: number; rx: number; ry: number; tx: number; ty: number };
};

export type HatSizing = { band: number; fit: number; rise: number; coat: "perch" | "press" };

export type HatDefinition<T extends Exclude<HatStyle, "none"> = Exclude<HatStyle, "none">> = {
  id: T;
  label: string;
  slot: "headwear";
  profile: "gem.crown.v1";
  format: "overlay2d";
  fit: HatSizing;
  paint(frame: FaceFrame, projection: HatFit): void;
};
