import type { Mesh, ShaderMaterial } from "three";

export type CoatStyle = {
  mode: number;
  length: number;
  lie: number;
  sway: number;
  clump: number;
  fall: number;
  bangs: number;
  gloss: number;
  dark: number;
  tip: number;
  hairline: number;
  back: number;
  strip: number;
  curl?: number;
  curlCycles?: number;
};

export type CoatGeometry = { weights: ArrayLike<number>; rest: number; face: number; unitPx: number };
export type CoatBand = { y: number; r: number } | null;
export type CoatPainter = (
  coat: Mesh,
  body: ShaderMaterial,
  style: CoatStyle | undefined,
  color: readonly number[] | "gem" | null | undefined,
  gem: CoatGeometry,
  band?: CoatBand,
) => void;

export type CoatDefinition<T extends string = string> = {
  id: T;
  label: string;
  slot: "hair" | "fur";
  profile: "gem.coat.v1";
  format: "coat";
  fit: { crown: number; press: number };
  style: CoatStyle;
  paint(painter: CoatPainter, coat: Mesh, body: ShaderMaterial, color: readonly number[] | "gem" | null | undefined, gem: CoatGeometry, band?: CoatBand, style?: CoatStyle): void;
};
