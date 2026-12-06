import type { GemOverlayPart } from "../gem-parts";

/** Renderer fixture matching the readable one-file local.hamburger-hat example. */
export const HAMBURGER_HAT_PREVIEW: GemOverlayPart = {
  schemaVersion: 1,
  kind: "part",
  id: "local.hamburger-hat",
  label: "Hamburger Hat",
  slot: "headwear",
  profile: "gem.crown.v1",
  visual: {
    format: "overlay2d",
    fit: { band: 0.2, fit: 0.55, rise: 0.28, coat: "perch" },
    poses: {
      default: [
        { shape: "ellipse", cx: 0, cy: -0.035, rx: 0.2, ry: 0.035, fill: "#D28A4B" },
        { shape: "roundedRect", x: -0.2, y: -0.1, width: 0.4, height: 0.05, radius: 0.02, fill: "#663723" },
        { shape: "polygon", points: [[-0.2, -0.1], [0.2, -0.1], [0.12, -0.14], [0.02, -0.08], [-0.09, -0.13]], fill: "#F7C747" },
        { shape: "ellipse", cx: 0, cy: -0.16, rx: 0.2, ry: 0.12, fill: "#E6A75B" },
      ],
    },
  },
};
