/**
 * Hats, drawn in 2D on the gem's head (gem-engine.ts fits each one to the
 * head's silhouette). Each hat is shaded like a real object under the key
 * light that lights the gem (up and to the left): domes and cones carry a
 * soft highlight and a shadowed side, brims show their underside, and every
 * hat casts a contact shadow onto the head. Materials read by their finish:
 * felt is matte, plastic and metal carry a sharp specular, knit and straw a
 * fine weave.
 */

import { BLACK, TAU, WHITE, hue, mix, rgba, star, type FaceFrame, type HatStyle, type Rgb } from "./gem-face";


/**
 * Where a hat goes, in canvas pixels (the engine reads it off the head's
 * silhouette, gem-engine.ts fitHat): the middle of its band, the head's up
 * direction and the hat's scale.
 */
export type HatFit = {
  x: number;
  y: number;
  /** Radians the head's up leans from the canvas's. */
  angle: number;
  /** Pixels per hat unit. */
  k: number;
  /** Below 1 when a tall hat is pressed down to stay inside the layout box. */
  squash: number;
  /** The head's sides at ear height and its crown, for headphones. */
  ears: { lx: number; ly: number; rx: number; ry: number; tx: number; ty: number };
};

/**
 * Each hat's band half-width in its own units, the share of the head's widest
 * half-width the band opens to (a beanie pulls down over the crown, a top hat
 * perches), and how far the hat rises above its band.
 */
export const HAT_SIZES: Record<Exclude<HatStyle, "none">, { band: number; fit: number; rise: number }> = {
  heartband: { band: 0.18, fit: 0.62, rise: 0.27 },
  rose: { band: 0.18, fit: 0.62, rise: 0.27 },
  leprechaun: { band: 0.125, fit: 0.42, rise: 0.3 },
  shamrock: { band: 0.18, fit: 0.62, rise: 0.27 },
  bunny: { band: 0.18, fit: 0.62, rise: 0.27 },
  eggshell: { band: 0.18, fit: 0.62, rise: 0.27 },
  starsstripes: { band: 0.125, fit: 0.42, rise: 0.3 },
  liberty: { band: 0.18, fit: 0.62, rise: 0.27 },
  pilgrim: { band: 0.125, fit: 0.42, rise: 0.3 },
  leafcrown: { band: 0.18, fit: 0.62, rise: 0.27 },
  newyearhat: { band: 0.125, fit: 0.42, rise: 0.3 },
  tiara: { band: 0.18, fit: 0.62, rise: 0.27 },
  party: { band: 0.15, fit: 0.36, rise: 0.41 },
  top: { band: 0.125, fit: 0.42, rise: 0.27 },
  beanie: { band: 0.21, fit: 0.84, rise: 0.25 },
  crown: { band: 0.19, fit: 0.46, rise: 0.24 },
  wizard: { band: 0.17, fit: 0.42, rise: 0.48 },
  cap: { band: 0.18, fit: 0.8, rise: 0.15 },
  headphones: { band: 0.3, fit: 1, rise: 0.06 },
  hardhat: { band: 0.2, fit: 0.84, rise: 0.17 },
  beret: { band: 0.21, fit: 0.74, rise: 0.12 },
  sailor: { band: 0.18, fit: 0.65, rise: 0.18 },
  chef: { band: 0.16, fit: 0.55, rise: 0.27 },
  cowboy: { band: 0.17, fit: 0.55, rise: 0.21 },
  bucket: { band: 0.19, fit: 0.72, rise: 0.18 },
  boater: { band: 0.17, fit: 0.55, rise: 0.16 },
  graduate: { band: 0.15, fit: 0.5, rise: 0.18 },
  aviator: { band: 0.2, fit: 0.8, rise: 0.19 },
  flower: { band: 0.14, fit: 0.5, rise: 0.28 },
  halo: { band: 0.14, fit: 0.5, rise: 0.21 },
  propeller: { band: 0.19, fit: 0.72, rise: 0.24 },
  witch: { band: 0.15, fit: 0.4, rise: 0.5 },
  horns: { band: 0.15, fit: 0.56, rise: 0.21 },
  pumpkin: { band: 0.17, fit: 0.4, rise: 0.26 },
  santa: { band: 0.19, fit: 0.78, rise: 0.34 },
  antlers: { band: 0.14, fit: 0.56, rise: 0.31 },
  elf: { band: 0.17, fit: 0.6, rise: 0.44 },
};

// ---------------------------------------------------------------------------
// The shading kit. Every hat is drawn in hat units times `k`, its band's
// middle at (0, 0) and up toward negative y. The key light comes from the
// upper left, as it does on the gem.

/** Lighter (v > 0, toward white) or darker (v < 0) than `c`. */
export const tone = (c: Rgb, v: number, a = 1) => rgba(v >= 0 ? mix(c, WHITE, v) : mix(c, BLACK, -v), a);
export const hex = (h: string): Rgb => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];

/** A round surface (dome, crown, pompom, lobe) lit from the upper left. `gloss` sharpens the highlight. */
export function domeFill(ctx: CanvasRenderingContext2D, c: Rgb, cx: number, cy: number, rx: number, ry: number, gloss = 0) {
  const r = Math.max(rx, ry);
  const g = ctx.createRadialGradient(cx - rx * 0.38, cy - ry * 0.5, 0, cx - rx * 0.12, cy - ry * 0.15, r * 1.3);
  g.addColorStop(0, tone(c, 0.42 + 0.3 * gloss));
  g.addColorStop(0.22 - 0.1 * gloss, tone(c, 0.12));
  g.addColorStop(0.62, tone(c, -0.18));
  g.addColorStop(1, tone(c, -0.55));
  return g;
}

/** A turned side (a cylinder or a cone) lit from the left: a bright stripe a quarter in, the far side in shadow. */
export function sideFill(ctx: CanvasRenderingContext2D, c: Rgb, x0: number, x1: number, gloss = 0) {
  const g = ctx.createLinearGradient(x0, 0, x1, 0);
  g.addColorStop(0, tone(c, -0.2));
  g.addColorStop(0.24, tone(c, 0.22 + 0.35 * gloss));
  g.addColorStop(0.3 + 0.04 * gloss, tone(c, 0.08 + 0.2 * gloss));
  g.addColorStop(0.55, tone(c, -0.06));
  g.addColorStop(1, tone(c, -0.52));
  return g;
}

/** Top to bottom: lit above, darker toward the band. */
export function dropFill(ctx: CanvasRenderingContext2D, c: Rgb, y0: number, y1: number, top = 0.22, bottom = -0.35) {
  const g = ctx.createLinearGradient(0, y0, 0, y1);
  g.addColorStop(0, tone(c, top));
  g.addColorStop(1, tone(c, bottom));
  return g;
}

/** A soft specular spot: white fading out over an ellipse. */
export function glint(ctx: CanvasRenderingContext2D, x: number, y: number, rx: number, ry: number, a = 0.6, angle = 0) {
  if (rx <= 0 || ry <= 0) return;
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angle);
  ctx.scale(1, ry / rx);
  const g = ctx.createRadialGradient(0, 0, 0, 0, 0, rx);
  g.addColorStop(0, `rgba(255,255,255,${a})`);
  g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.arc(0, 0, rx, 0, TAU);
  ctx.fill();
  ctx.restore();
}

/** The shadow a hat casts on the head just under its band. */
export function contactShadow(ctx: CanvasRenderingContext2D, k: number, half: number, a = 0.4) {
  ctx.save();
  ctx.translate(0.01 * k, 0.018 * k);
  ctx.scale(1, 0.055 / half);
  const g = ctx.createRadialGradient(0, 0, 0, 0, 0, half * k);
  g.addColorStop(0, `rgba(0,0,0,${a})`);
  g.addColorStop(0.65, `rgba(0,0,0,${a * 0.55})`);
  g.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.arc(0, 0, half * k, 0, TAU);
  ctx.fill();
  ctx.restore();
}

/** A thin edge in a deep tone of the material, so a hat holds its shape on a dark page without a cartoon outline. */
export function edge(ctx: CanvasRenderingContext2D, c: Rgb, k: number, a = 0.8) {
  ctx.strokeStyle = tone(c, -0.62, a);
  ctx.lineWidth = Math.max(0.6, 0.008 * k);
  ctx.stroke();
}

/** A brim seen from a little above: its underside shows as a darker band beneath the lit top. */
export function brim(ctx: CanvasRenderingContext2D, c: Rgb, cx: number, cy: number, rx: number, ry: number, thick: number, tilt = 0) {
  ctx.fillStyle = tone(c, -0.5);
  ctx.beginPath();
  ctx.ellipse(cx, cy + thick, rx, ry, tilt, 0, TAU);
  ctx.fill();
  const g = ctx.createLinearGradient(cx - rx, cy - ry, cx + rx * 0.8, cy + ry);
  g.addColorStop(0, tone(c, 0.24));
  g.addColorStop(0.45, tone(c, 0.02));
  g.addColorStop(1, tone(c, -0.32));
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.ellipse(cx, cy, rx, ry, tilt, 0, TAU);
  ctx.fill();
}

/** A fluffy ball (a pompom, fur trim): overlapping tufts, each lit, so its edge is soft and uneven. */
export function fluff(ctx: CanvasRenderingContext2D, c: Rgb, x: number, y: number, r: number, seed = 0) {
  const tufts = 9;
  for (let pass = 0; pass < 2; pass += 1) {
    for (let i = 0; i < tufts; i += 1) {
      const a = (i / tufts) * TAU + seed;
      const reach = pass ? 0.35 : 0.62;
      const tx = x + Math.cos(a) * r * reach;
      const ty = y + Math.sin(a) * r * reach;
      const tr = r * (pass ? 0.5 : 0.45);
      ctx.fillStyle = domeFill(ctx, c, tx, ty, tr, tr);
      ctx.beginPath();
      ctx.arc(tx, ty, tr, 0, TAU);
      ctx.fill();
    }
  }
  ctx.fillStyle = domeFill(ctx, c, x, y, r * 0.55, r * 0.55);
  ctx.beginPath();
  ctx.arc(x, y, r * 0.55, 0, TAU);
  ctx.fill();
}

/** Fine parallel lines over the current clip: knit ribs, straw weave, stitching. */
function hatch(ctx: CanvasRenderingContext2D, k: number, x0: number, x1: number, y0: number, y1: number, step: number, slope: number, color: string, width: number) {
  ctx.strokeStyle = color;
  ctx.lineWidth = Math.max(0.5, width * k);
  ctx.beginPath();
  for (let x = x0 - Math.abs(slope) * (y1 - y0); x <= x1 + Math.abs(slope) * (y1 - y0); x += step) {
    ctx.moveTo(x * k, y1 * k);
    ctx.lineTo((x + slope * (y1 - y0)) * k, y0 * k);
  }
  ctx.stroke();
}

/** A jewel: a faceted dome with a bright catchlight. */
function jewel(ctx: CanvasRenderingContext2D, c: Rgb, x: number, y: number, r: number) {
  ctx.fillStyle = domeFill(ctx, c, x, y, r, r, 0.6);
  ctx.beginPath();
  ctx.arc(x, y, r, 0, TAU);
  ctx.fill();
  ctx.strokeStyle = tone(c, -0.6, 0.7);
  ctx.lineWidth = Math.max(0.4, r * 0.18);
  ctx.stroke();
  glint(ctx, x - r * 0.35, y - r * 0.35, r * 0.4, r * 0.3, 0.9);
}

const GOLD = hex("#d9a21b");
const WOOD = hex("#7a4a26");

function headphones(f: FaceFrame, fit: HatFit) {
  const { ctx } = f;
  const { lx, ly, rx, ry, ty } = fit.ears;
  const w = Math.hypot(rx - lx, ry - ly);
  const cup = w * 0.13;
  const shell = hex("#24252c");
  // The band arcs over the crown from cup to cup and rests on it: a cubic's midpoint is (P0 + 3 C1 + 3 C2 + P3) / 8,
  // so the controls sit where the arc's top lands on the crown instead of a cup's height above it.
  const band = Math.max(1.4, w * 0.075);
  const y0 = (ly + ry) / 2 - cup * 0.9;
  const top = ty + band * 0.3;
  const yc = (8 * top - 2 * y0) / 6;
  ctx.lineCap = "round";
  ctx.strokeStyle = "#141519";
  ctx.lineWidth = band;
  ctx.beginPath();
  ctx.moveTo(lx, ly - cup * 0.9);
  ctx.bezierCurveTo(lx - cup * 0.2, yc, rx + cup * 0.2, yc, rx, ry - cup * 0.9);
  ctx.stroke();
  // A lit edge along the band's top.
  ctx.strokeStyle = "rgba(255,255,255,0.24)";
  ctx.lineWidth = Math.max(0.6, band * 0.22);
  ctx.beginPath();
  ctx.moveTo(lx, ly - cup * 0.9 - band * 0.3);
  ctx.bezierCurveTo(lx - cup * 0.2, yc - band * 0.3, rx + cup * 0.2, yc - band * 0.3, rx, ry - cup * 0.9 - band * 0.3);
  ctx.stroke();
  for (const [x, y, side] of [[lx, ly, -1], [rx, ry, 1]] as const) {
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(fit.angle);
    // The cushion against the head, then the shell, then its accent ring.
    ctx.fillStyle = "#0f1013";
    ctx.beginPath();
    ctx.roundRect(-cup * 0.6 - side * cup * 0.1, -cup * 0.98, cup * 1.2, cup * 1.96, cup * 0.5);
    ctx.fill();
    ctx.fillStyle = domeFill(ctx, shell, side * cup * 0.12, 0, cup * 0.6, cup * 0.95, 0.5);
    ctx.beginPath();
    ctx.roundRect(-cup * 0.55 + side * cup * 0.12, -cup * 0.95, cup * 1.1, cup * 1.9, cup * 0.45);
    ctx.fill();
    ctx.strokeStyle = rgba(mix(f.rgb, WHITE, 0.4));
    ctx.lineWidth = Math.max(0.8, cup * 0.14);
    ctx.beginPath();
    ctx.roundRect(-cup * 0.38 + side * cup * 0.12, -cup * 0.75, cup * 0.76, cup * 1.5, cup * 0.32);
    ctx.stroke();
    glint(ctx, -cup * 0.15 + side * cup * 0.12, -cup * 0.45, cup * 0.22, cup * 0.4, 0.45);
    ctx.restore();
  }
}

export function drawHat(f: FaceFrame, fit: HatFit) {
  if (f.hat === "none") return;
  const { ctx } = f;
  if (f.hat === "headphones") {
    headphones(f, fit);
    return;
  }
  const k = fit.k;
  const accent = hslRgb((hue(f.rgb) + 150) % 360, 0.82, 0.58);
  ctx.save();
  ctx.translate(fit.x, fit.y);
  ctx.rotate(fit.angle);
  ctx.scale(1, fit.squash);
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  // Floating and bony hats cast no band shadow; the rest press on the head.
  if (f.hat !== "halo" && f.hat !== "horns" && f.hat !== "antlers" && f.hat !== "flower") {
    contactShadow(ctx, k, HAT_SIZES[f.hat].band * 1.05);
  }
  drawHatBody(f, f.hat, k, accent);
  ctx.restore();
}

/** h 0..360, s and l 0..1. */
export function hslRgb(h: number, s: number, l: number): Rgb {
  const a = s * Math.min(l, 1 - l);
  const at = (n: number) => {
    const m = (n + h / 30) % 12;
    return Math.round(255 * (l - a * Math.max(-1, Math.min(m - 3, 9 - m, 1))));
  };
  return [at(0), at(8), at(4)];
}

function drawHatBody(f: FaceFrame, hat: Exclude<HatStyle, "none" | "headphones">, k: number, accent: Rgb) {
  const { ctx } = f;
  switch (hat) {
    case "leprechaun":
    case "starsstripes":
    case "pilgrim":
    case "newyearhat": {
      const cloth = hex(hat === "leprechaun" ? "#177342" : hat === "starsstripes" ? "#f3ede5" : hat === "pilgrim" ? "#29262a" : "#4a4485");
      brim(ctx, cloth, 0, 0, 0.21*k, 0.045*k, 0.012*k);
      ctx.beginPath(); ctx.moveTo(-0.125*k, 0); ctx.lineTo(-0.12*k, -0.27*k); ctx.lineTo(0.12*k, -0.27*k); ctx.lineTo(0.125*k, 0); ctx.closePath();
      ctx.fillStyle = sideFill(ctx, cloth, -0.125*k, 0.125*k, 0.5); ctx.fill(); edge(ctx, cloth, k);
      ctx.save(); ctx.clip();
      if (hat === "starsstripes") {
        ctx.fillStyle = "#ba3446";
        for (let x=-0.12; x<0.13; x+=0.06) ctx.fillRect(x*k,-0.27*k,0.025*k,0.2*k);
      }
      if (hat === "newyearhat") {
        ctx.fillStyle = "#f3d884";
        for (let i=0;i<32;i++) { ctx.beginPath(); ctx.arc((-0.11+(i*0.071)%0.22)*k,(-0.25+(i*0.047)%0.17)*k,0.004*k,0,TAU); ctx.fill(); }
      }
      ctx.restore();
      ctx.fillStyle = hat === "starsstripes" ? "#244b86" : "#1a1b24"; ctx.fillRect(-0.125*k,-0.075*k,0.25*k,0.055*k);
      if (hat === "newyearhat") {
        const now = new Date(); const year = now.getFullYear() + (now.getMonth() === 11 ? 1 : 0);
        ctx.fillStyle = "#f7dc87"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.font = `bold ${0.045*k}px sans-serif`; ctx.fillText(String(year),0,-0.048*k);
      } else if (hat === "starsstripes") {
        ctx.fillStyle = "#ffffff"; for (let x=-0.09;x<=0.09;x+=0.045) {ctx.beginPath();ctx.arc(x*k,-0.047*k,0.007*k,0,TAU);ctx.fill();}
      } else {
        ctx.strokeStyle = "#e8c261"; ctx.lineWidth = 0.012*k; ctx.strokeRect(-0.035*k,-0.074*k,0.07*k,0.052*k);
      }
      glint(ctx,-0.07*k,-0.17*k,0.02*k,0.08*k,0.35); break;
    }
    case "heartband":
    case "shamrock":
    case "bunny":
    case "rose":
    case "eggshell":
    case "liberty":
    case "leafcrown":
    case "tiara": {
      const color = hex(hat === "heartband" || hat === "rose" ? "#cb3e60" : hat === "shamrock" ? "#30965a" : hat === "bunny" || hat === "eggshell" ? "#f4eae5" : hat === "liberty" ? "#84b8a0" : hat === "leafcrown" ? "#bd7135" : "#d7c8e8");
      if (hat === "eggshell") {
        // The top of a dyed egg, worn like a just-hatched chick: a lilac dome, a painted zigzag band and dots, a cracked rim.
        const shell = hex("#c9b6ec"), paint = "#8fd6b4";
        ctx.beginPath();ctx.moveTo(-0.17*k,0);ctx.bezierCurveTo(-0.17*k,-0.2*k,-0.08*k,-0.27*k,0,-0.27*k);ctx.bezierCurveTo(0.08*k,-0.27*k,0.17*k,-0.2*k,0.17*k,0);
        for (let i=1;i<=8;i++) ctx.lineTo((0.17-i*0.0425)*k, i%2 ? -0.045*k : 0);
        ctx.closePath();ctx.fillStyle=domeFill(ctx,shell,0,-0.12*k,0.17*k,0.16*k);ctx.fill();
        ctx.save();ctx.clip();
        ctx.beginPath();for (let i=0;i<=10;i++) ctx.lineTo((-0.2+i*0.04)*k,(i%2 ? -0.1 : -0.135)*k);ctx.strokeStyle=paint;ctx.lineWidth=0.022*k;ctx.stroke();
        ctx.fillStyle="#f4d27a";for (const [x,y] of [[-0.08,-0.19],[0.03,-0.215],[0.1,-0.17],[-0.12,-0.06],[0.06,-0.055]]){ctx.beginPath();ctx.arc(x*k,y*k,0.014*k,0,TAU);ctx.fill();}
        ctx.restore();
        edge(ctx,shell,k);glint(ctx,-0.07*k,-0.2*k,0.025*k,0.05*k,0.55); break;
      }
      ctx.beginPath();ctx.ellipse(0,0,0.18*k,0.035*k,0,Math.PI,TAU);ctx.strokeStyle=sideFill(ctx,color,-0.18*k,0.18*k,0.6);ctx.lineWidth=0.025*k;ctx.stroke();
      if (hat === "bunny") {
        for(const side of [-1,1]) {ctx.save();ctx.translate(side*0.095*k,-0.12*k);ctx.rotate(side*0.24);ctx.beginPath();ctx.ellipse(0,0,0.055*k,0.16*k,0,0,TAU);ctx.fillStyle=domeFill(ctx,color,0,0,0.055*k,0.16*k);ctx.fill();edge(ctx,color,k);ctx.beginPath();ctx.ellipse(0,-0.01*k,0.025*k,0.115*k,0,0,TAU);ctx.fillStyle="#e6a6b5";ctx.fill();ctx.restore();}
      } else if (hat === "heartband" || hat === "shamrock") {
        for(const side of [-1,1]) {const x=side*0.11*k, y=-0.20*k;ctx.strokeStyle=hat === "heartband" ? "#cbaab4" : "#388252";ctx.lineWidth=0.012*k;ctx.beginPath();ctx.moveTo(side*0.09*k,0);ctx.quadraticCurveTo(x,-0.08*k,x,y);ctx.stroke();ctx.fillStyle=domeFill(ctx,color,x,y,0.055*k,0.055*k,0.3);ctx.beginPath();if(hat === "heartband") {ctx.moveTo(x,y+0.045*k);ctx.bezierCurveTo(x-0.1*k,y-0.015*k,x-0.045*k,y-0.08*k,x,y-0.035*k);ctx.bezierCurveTo(x+0.045*k,y-0.08*k,x+0.1*k,y-0.015*k,x,y+0.045*k);}else {for(let i=0;i<3;i++){const a=i*TAU/3;ctx.moveTo(x+Math.cos(a)*0.027*k+0.027*k,y+Math.sin(a)*0.027*k);ctx.arc(x+Math.cos(a)*0.027*k,y+Math.sin(a)*0.027*k,0.027*k,0,TAU);}}ctx.fill();}
      } else if (hat === "rose") {
        // One red rose tucked into the band: two leaves, a cupped bloom, petals spiralling into the bud.
        const x=0.07*k, y=-0.07*k, leaf=hex("#3f8f4e");
        for (const side of [-1,1]) {ctx.beginPath();ctx.ellipse(x+side*0.06*k,y+0.03*k,0.045*k,0.018*k,side*0.5,0,TAU);ctx.fillStyle=sideFill(ctx,leaf,x-0.1*k,x+0.1*k);ctx.fill();}
        ctx.beginPath();ctx.arc(x,y,0.058*k,0,TAU);ctx.fillStyle=domeFill(ctx,color,x,y,0.058*k,0.058*k);ctx.fill();
        ctx.strokeStyle="rgba(90,10,30,0.55)";ctx.lineWidth=0.007*k;
        for (let i=0;i<3;i++){const r=(0.045-i*0.014)*k;ctx.beginPath();ctx.arc(x+0.004*k*i,y-0.004*k*i,r,-2.6+i*0.9,0.6+i*0.9);ctx.stroke();}
        glint(ctx,x-0.02*k,y-0.025*k,0.014*k,0.008*k,0.6);
      } else if (hat === "leafcrown") {
        for (let i=0;i<5;i++) {
          const x=(i-2)*0.075*k, y=-0.055*k;
          ctx.save();ctx.translate(x,y);ctx.rotate((i-2)*0.25);
          ctx.beginPath();ctx.moveTo(0,0.04*k);ctx.quadraticCurveTo(-0.065*k,-0.025*k,0,-0.11*k);ctx.quadraticCurveTo(0.065*k,-0.025*k,0,0.04*k);ctx.fillStyle=sideFill(ctx,color,-0.05*k,0.05*k);ctx.fill();edge(ctx,color,k,0.5);
          ctx.beginPath();ctx.moveTo(0,0.025*k);ctx.lineTo(0,-0.09*k);ctx.strokeStyle="rgba(255,226,160,0.65)";ctx.lineWidth=0.004*k;ctx.stroke();ctx.restore();
        }
      } else if (hat === "tiara") {
        ctx.strokeStyle=sideFill(ctx,color,-0.18*k,0.18*k,0.8);ctx.lineWidth=0.014*k;
        ctx.beginPath();ctx.moveTo(-0.17*k,-0.005*k);ctx.quadraticCurveTo(-0.12*k,-0.13*k,-0.07*k,-0.04*k);ctx.quadraticCurveTo(0,-0.21*k,0.07*k,-0.04*k);ctx.quadraticCurveTo(0.12*k,-0.13*k,0.17*k,-0.005*k);ctx.save();ctx.strokeStyle=tone(color,-0.62);ctx.lineWidth=0.025*k;ctx.stroke();ctx.restore();ctx.stroke();
        for(const [x,y] of [[-0.12,-0.075],[0,-0.13],[0.12,-0.075]]){ctx.beginPath();ctx.arc(x*k,y*k,0.022*k,0,TAU);ctx.fillStyle=domeFill(ctx,color,x*k,y*k,0.022*k,0.022*k,1);ctx.fill();edge(ctx,color,k);glint(ctx,(x-0.006)*k,(y-0.006)*k,0.012*k,0.012*k,0.9);}
      } else {
        // Lady Liberty's crown: seven verdigris rays fanning out from a windowed band.
        for(let i=-3;i<=3;i++){ctx.save();ctx.translate(0,0.02*k);ctx.rotate(i*0.27);ctx.beginPath();ctx.moveTo(-0.022*k,-0.05*k);ctx.lineTo(0,-0.25*k);ctx.lineTo(0.022*k,-0.05*k);ctx.closePath();ctx.fillStyle=sideFill(ctx,color,-0.022*k,0.022*k,0.6);ctx.fill();edge(ctx,color,k);ctx.restore();}
        ctx.beginPath();ctx.ellipse(0,-0.01*k,0.17*k,0.055*k,0,Math.PI,TAU);ctx.lineTo(0.17*k,0.01*k);ctx.ellipse(0,0.01*k,0.17*k,0.03*k,0,0,Math.PI);ctx.closePath();ctx.fillStyle=sideFill(ctx,color,-0.17*k,0.17*k,0.6);ctx.fill();edge(ctx,color,k,0.5);
        ctx.fillStyle="rgba(230,250,240,0.75)";for(let i=-2;i<=2;i++){ctx.beginPath();ctx.ellipse(i*0.055*k,-0.035*k+Math.abs(i)*0.008*k,0.012*k,0.009*k,0,0,TAU);ctx.fill();}
      }
      break;
    }
    case "party": {
      // A foil cone: lit stripe down the left, stripes wrapping round, a fluffy pompom on top.
      ctx.beginPath();
      ctx.moveTo(-0.15 * k, 0);
      ctx.quadraticCurveTo(0, 0.025 * k, 0.15 * k, 0);
      ctx.lineTo(0, -0.36 * k);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, accent, -0.15 * k, 0.15 * k, 0.6);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.lineWidth = 0.035 * k;
      for (let i = 0; i < 5; i += 1) {
        const y = -i * 0.085 * k;
        const g = ctx.createLinearGradient(-0.15 * k, 0, 0.15 * k, 0);
        g.addColorStop(0, "rgba(255,255,255,0.55)");
        g.addColorStop(0.3, "rgba(255,255,255,0.95)");
        g.addColorStop(1, "rgba(200,200,215,0.55)");
        ctx.strokeStyle = g;
        ctx.beginPath();
        ctx.moveTo(-0.2 * k, y + 0.01 * k);
        ctx.quadraticCurveTo(0, y - 0.05 * k, 0.2 * k, y - 0.1 * k);
        ctx.stroke();
      }
      glint(ctx, -0.06 * k, -0.13 * k, 0.025 * k, 0.12 * k, 0.5, 0.35);
      ctx.restore();
      edge(ctx, accent, k, 0.6);
      fluff(ctx, hex("#fff3c4"), 0, -0.37 * k, 0.05 * k, 0.4);
      break;
    }
    case "top": {
      // Black silk: a satin sheen running up the crown, the band in the gem's own color.
      const silk = hex("#202027");
      brim(ctx, silk, 0, 0, 0.21 * k, 0.045 * k, 0.012 * k);
      ctx.beginPath();
      ctx.moveTo(-0.125 * k, 0);
      ctx.lineTo(-0.118 * k, -0.27 * k);
      ctx.lineTo(0.118 * k, -0.27 * k);
      ctx.lineTo(0.125 * k, 0);
      ctx.quadraticCurveTo(0, 0.022 * k, -0.125 * k, 0);
      ctx.fillStyle = sideFill(ctx, silk, -0.125 * k, 0.125 * k, 0.7);
      ctx.fill();
      ctx.strokeStyle = "rgba(190,190,205,0.8)";
      ctx.lineWidth = Math.max(0.8, 0.014 * k);
      ctx.stroke();
      ctx.fillStyle = dropFill(ctx, silk, -0.29 * k, -0.25 * k, 0.32, 0);
      ctx.beginPath();
      ctx.ellipse(0, -0.27 * k, 0.118 * k, 0.022 * k, 0, 0, TAU);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-0.124 * k, -0.07 * k);
      ctx.lineTo(0.124 * k, -0.07 * k);
      ctx.lineTo(0.125 * k, -0.018 * k);
      ctx.quadraticCurveTo(0, 0.004 * k, -0.125 * k, -0.018 * k);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, f.rgb, -0.125 * k, 0.125 * k, 0.4);
      ctx.fill();
      ctx.stroke();
      glint(ctx, -0.065 * k, -0.17 * k, 0.018 * k, 0.09 * k, 0.32);
      break;
    }
    case "beanie": {
      // Knit wool: ribs that follow the dome, a folded cuff, a fluffy pompom.
      const wool = hslRgb((hue(f.rgb) + 30) % 360, 0.55, 0.5);
      ctx.beginPath();
      ctx.ellipse(0, -0.02 * k, 0.19 * k, 0.18 * k, 0, Math.PI, TAU);
      ctx.closePath();
      ctx.fillStyle = domeFill(ctx, wool, 0, -0.1 * k, 0.19 * k, 0.12 * k);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.strokeStyle = tone(wool, -0.4, 0.45);
      ctx.lineWidth = Math.max(0.5, 0.01 * k);
      for (let i = -5; i <= 5; i += 1) {
        ctx.beginPath();
        ctx.moveTo(i * 0.036 * k, -0.02 * k);
        ctx.quadraticCurveTo(i * 0.026 * k, -0.17 * k, 0, -0.2 * k);
        ctx.stroke();
      }
      ctx.restore();
      ctx.beginPath();
      ctx.roundRect(-0.21 * k, -0.065 * k, 0.42 * k, 0.085 * k, 0.035 * k);
      ctx.fillStyle = sideFill(ctx, mix(wool, BLACK, 0.12), -0.21 * k, 0.21 * k);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.strokeStyle = tone(wool, -0.45, 0.55);
      ctx.lineWidth = Math.max(0.5, 0.012 * k);
      for (let i = -11; i <= 11; i += 1) {
        ctx.beginPath();
        ctx.moveTo(i * 0.019 * k, -0.065 * k);
        ctx.lineTo(i * 0.019 * k, 0.02 * k);
        ctx.stroke();
      }
      ctx.restore();
      fluff(ctx, hex("#f4f1ea"), 0, -0.22 * k, 0.055 * k, 0.8);
      break;
    }
    case "crown": {
      // Polished gold: hard highlights, dark creases, pearls on the points, cut jewels on the band.
      ctx.beginPath();
      ctx.moveTo(-0.18 * k, 0);
      ctx.lineTo(-0.2 * k, -0.2 * k);
      ctx.lineTo(-0.09 * k, -0.1 * k);
      ctx.lineTo(0, -0.24 * k);
      ctx.lineTo(0.09 * k, -0.1 * k);
      ctx.lineTo(0.2 * k, -0.2 * k);
      ctx.lineTo(0.18 * k, 0);
      ctx.quadraticCurveTo(0, 0.025 * k, -0.18 * k, 0);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, GOLD, -0.2 * k, 0.2 * k, 1);
      ctx.fill();
      ctx.strokeStyle = "#6e4c00";
      ctx.lineWidth = Math.max(0.6, 0.009 * k);
      ctx.stroke();
      // The band: a raised rim with a bright top edge.
      ctx.beginPath();
      ctx.moveTo(-0.185 * k, -0.075 * k);
      ctx.lineTo(0.185 * k, -0.075 * k);
      ctx.lineTo(0.18 * k, 0);
      ctx.quadraticCurveTo(0, 0.025 * k, -0.18 * k, 0);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, mix(GOLD, BLACK, 0.12), -0.19 * k, 0.19 * k, 1);
      ctx.fill();
      ctx.strokeStyle = "rgba(255,246,200,0.8)";
      ctx.lineWidth = Math.max(0.5, 0.008 * k);
      ctx.beginPath();
      ctx.moveTo(-0.18 * k, -0.074 * k);
      ctx.lineTo(0.18 * k, -0.074 * k);
      ctx.stroke();
      for (const [x, y] of [[-0.2, -0.2], [0, -0.24], [0.2, -0.2]]) {
        ctx.fillStyle = domeFill(ctx, hex("#f4f0e6"), x * k, y * k, 0.024 * k, 0.024 * k, 0.6);
        ctx.beginPath();
        ctx.arc(x * k, y * k, 0.024 * k, 0, TAU);
        ctx.fill();
      }
      for (const [color, x] of [[hex("#d0202e"), -0.1], [f.rgb, 0], [hex("#2464d8"), 0.1]] as const) {
        jewel(ctx, color, x * k, -0.038 * k, 0.026 * k);
      }
      glint(ctx, -0.12 * k, -0.13 * k, 0.012 * k, 0.05 * k, 0.8);
      break;
    }
    case "wizard": {
      // Felted velvet with a soft bend at the tip and stars that catch the light.
      const felt = hex("#4a2a8f");
      brim(ctx, felt, 0, 0, 0.25 * k, 0.045 * k, 0.012 * k);
      ctx.beginPath();
      ctx.moveTo(-0.17 * k, 0);
      ctx.quadraticCurveTo(-0.02 * k, -0.3 * k, 0.12 * k, -0.48 * k);
      ctx.quadraticCurveTo(0.06 * k, -0.24 * k, 0.17 * k, 0);
      ctx.quadraticCurveTo(0, 0.02 * k, -0.17 * k, 0);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, felt, -0.17 * k, 0.17 * k);
      ctx.fill();
      edge(ctx, felt, k, 0.7);
      for (const [x, y, r] of [[-0.04, -0.12, 0.03], [0.05, -0.26, 0.022], [-0.08, -0.04, 0.018]]) {
        glint(ctx, x * k, y * k, r * 1.6 * k, r * 1.6 * k, 0.35);
        ctx.fillStyle = "#ffe27a";
        star(ctx, x * k, y * k, r * k);
      }
      break;
    }
    case "cap": {
      // A six-panel cap: seams meeting at the button, a stiff visor with its underside in shade.
      ctx.beginPath();
      ctx.ellipse(0.17 * k, 0.004 * k, 0.15 * k, 0.035 * k, 0.08, 0, TAU);
      ctx.fillStyle = tone(accent, -0.5);
      ctx.fill();
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.18 * k, 0.14 * k, 0, Math.PI, TAU);
      ctx.closePath();
      ctx.fillStyle = domeFill(ctx, accent, 0, -0.07 * k, 0.18 * k, 0.1 * k);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.strokeStyle = tone(accent, -0.5, 0.55);
      ctx.lineWidth = Math.max(0.5, 0.008 * k);
      for (const x of [-0.12, -0.04, 0.04, 0.12]) {
        ctx.beginPath();
        ctx.moveTo(x * 1.4 * k, 0);
        ctx.quadraticCurveTo(x * 0.9 * k, -0.11 * k, 0, -0.14 * k);
        ctx.stroke();
      }
      ctx.restore();
      ctx.beginPath();
      ctx.ellipse(0.17 * k, -0.005 * k, 0.15 * k, 0.035 * k, 0.08, 0, TAU);
      const visor = ctx.createLinearGradient(0.02 * k, -0.04 * k, 0.32 * k, 0.03 * k);
      visor.addColorStop(0, tone(accent, -0.15));
      visor.addColorStop(0.4, tone(accent, 0.15));
      visor.addColorStop(1, tone(accent, -0.3));
      ctx.fillStyle = visor;
      ctx.fill();
      ctx.fillStyle = domeFill(ctx, accent, 0, -0.142 * k, 0.022 * k, 0.016 * k);
      ctx.beginPath();
      ctx.ellipse(0, -0.142 * k, 0.022 * k, 0.016 * k, 0, 0, TAU);
      ctx.fill();
      break;
    }
    case "hardhat": {
      // Glossy molded plastic: a raised ridge, a sharp specular streak, a rolled brim.
      const plastic = hex("#f2bd12");
      brim(ctx, plastic, 0, 0, 0.26 * k, 0.035 * k, 0.012 * k);
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.2 * k, 0.16 * k, 0, Math.PI, TAU);
      ctx.closePath();
      ctx.fillStyle = domeFill(ctx, plastic, 0, -0.08 * k, 0.2 * k, 0.11 * k, 0.8);
      ctx.fill();
      edge(ctx, plastic, k, 0.6);
      ctx.lineWidth = Math.max(0.8, 0.03 * k);
      ctx.strokeStyle = tone(plastic, -0.25);
      ctx.beginPath();
      ctx.moveTo(0, -0.16 * k);
      ctx.lineTo(0, -0.01 * k);
      ctx.stroke();
      ctx.lineWidth = Math.max(0.5, 0.01 * k);
      ctx.strokeStyle = tone(plastic, 0.5);
      ctx.beginPath();
      ctx.moveTo(-0.008 * k, -0.155 * k);
      ctx.lineTo(-0.008 * k, -0.015 * k);
      ctx.stroke();
      glint(ctx, -0.1 * k, -0.1 * k, 0.05 * k, 0.018 * k, 0.85, -0.7);
      break;
    }
    case "beret": {
      // Soft wool felt, pulled to one side, its edge rolled under.
      const felt = hex("#a81e28");
      ctx.beginPath();
      ctx.ellipse(-0.03 * k, -0.025 * k, 0.21 * k, 0.05 * k, -0.15, 0, TAU);
      ctx.fillStyle = tone(felt, -0.5);
      ctx.fill();
      ctx.beginPath();
      ctx.ellipse(-0.03 * k, -0.05 * k, 0.22 * k, 0.075 * k, -0.15, 0, TAU);
      ctx.fillStyle = domeFill(ctx, felt, -0.03 * k, -0.06 * k, 0.22 * k, 0.075 * k);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.globalAlpha *= 0.18;
      hatch(ctx, k, -0.26, 0.2, -0.13, 0.03, 0.012, 0.4, "#000", 0.004);
      ctx.restore();
      ctx.strokeStyle = tone(felt, -0.5);
      ctx.lineWidth = Math.max(0.8, 0.012 * k);
      ctx.beginPath();
      ctx.moveTo(-0.03 * k, -0.11 * k);
      ctx.quadraticCurveTo(-0.025 * k, -0.135 * k, -0.01 * k, -0.14 * k);
      ctx.stroke();
      break;
    }
    case "sailor": {
      // Starched white cotton: the shade falls round its far side, a navy band, a stitched top.
      const cotton = hex("#f5f2e8");
      ctx.beginPath();
      ctx.moveTo(-0.18 * k, 0);
      ctx.lineTo(-0.14 * k, -0.15 * k);
      ctx.quadraticCurveTo(0, -0.2 * k, 0.14 * k, -0.15 * k);
      ctx.lineTo(0.18 * k, 0);
      ctx.quadraticCurveTo(0, 0.025 * k, -0.18 * k, 0);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, cotton, -0.18 * k, 0.18 * k);
      ctx.fill();
      edge(ctx, hex("#8a8a96"), k);
      ctx.save();
      ctx.clip();
      ctx.setLineDash([0.012 * k, 0.012 * k]);
      ctx.strokeStyle = "rgba(90,90,110,0.45)";
      ctx.lineWidth = Math.max(0.5, 0.006 * k);
      ctx.beginPath();
      ctx.moveTo(-0.13 * k, -0.13 * k);
      ctx.quadraticCurveTo(0, -0.175 * k, 0.13 * k, -0.13 * k);
      ctx.stroke();
      ctx.restore();
      ctx.beginPath();
      ctx.moveTo(-0.17 * k, -0.045 * k);
      ctx.lineTo(0.17 * k, -0.045 * k);
      ctx.lineTo(0.18 * k, 0);
      ctx.quadraticCurveTo(0, 0.025 * k, -0.18 * k, 0);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, hex("#244773"), -0.18 * k, 0.18 * k);
      ctx.fill();
      break;
    }
    case "chef": {
      // Starched linen: a pleated band and a puffed top in three soft lobes.
      const linen = hex("#f7f5ee");
      ctx.beginPath();
      ctx.moveTo(-0.14 * k, -0.1 * k);
      ctx.bezierCurveTo(-0.27 * k, -0.15 * k, -0.19 * k, -0.27 * k, -0.08 * k, -0.22 * k);
      ctx.bezierCurveTo(-0.04 * k, -0.32 * k, 0.07 * k, -0.32 * k, 0.09 * k, -0.22 * k);
      ctx.bezierCurveTo(0.2 * k, -0.27 * k, 0.27 * k, -0.15 * k, 0.14 * k, -0.1 * k);
      ctx.closePath();
      ctx.fillStyle = tone(linen, -0.08);
      ctx.fill();
      edge(ctx, hex("#9a9a9a"), k, 0.55);
      for (const [x, y, r] of [[-0.15, -0.17, 0.08], [0.15, -0.17, 0.08], [0, -0.23, 0.095]]) {
        ctx.fillStyle = domeFill(ctx, linen, x * k, y * k, r * k, r * k);
        ctx.beginPath();
        ctx.arc(x * k, y * k, r * k, 0, TAU);
        ctx.fill();
        edge(ctx, linen, k);
      }
      ctx.beginPath();
      ctx.roundRect(-0.15 * k, -0.13 * k, 0.3 * k, 0.14 * k, 0.02 * k);
      ctx.fillStyle = sideFill(ctx, linen, -0.15 * k, 0.15 * k);
      ctx.fill();
      edge(ctx, hex("#9a9a9a"), k, 0.5);
      ctx.save();
      ctx.clip();
      ctx.strokeStyle = "rgba(120,120,130,0.35)";
      ctx.lineWidth = Math.max(0.5, 0.008 * k);
      for (let i = -6; i <= 6; i += 1) {
        ctx.beginPath();
        ctx.moveTo(i * 0.024 * k, -0.13 * k);
        ctx.lineTo(i * 0.024 * k, 0.01 * k);
        ctx.stroke();
      }
      ctx.restore();
      break;
    }
    case "cowboy": {
      // Oiled leather: a pinched crown with a crease down the middle, a curled brim, a stitched band.
      const hide = hex("#a86f38");
      ctx.beginPath();
      ctx.moveTo(-0.29 * k, -0.055 * k);
      ctx.quadraticCurveTo(-0.24 * k, 0.09 * k, 0, 0.035 * k);
      ctx.quadraticCurveTo(0.24 * k, 0.09 * k, 0.29 * k, -0.055 * k);
      ctx.quadraticCurveTo(0, 0.02 * k, -0.29 * k, -0.055 * k);
      ctx.fillStyle = tone(hide, -0.45);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-0.16 * k, -0.02 * k);
      ctx.lineTo(-0.13 * k, -0.17 * k);
      ctx.quadraticCurveTo(-0.07 * k, -0.23 * k, 0, -0.16 * k);
      ctx.quadraticCurveTo(0.07 * k, -0.23 * k, 0.13 * k, -0.17 * k);
      ctx.lineTo(0.16 * k, -0.02 * k);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, hide, -0.16 * k, 0.16 * k);
      ctx.fill();
      edge(ctx, hide, k, 0.7);
      ctx.strokeStyle = tone(hide, -0.45, 0.8);
      ctx.lineWidth = Math.max(0.6, 0.012 * k);
      ctx.beginPath();
      ctx.moveTo(0, -0.158 * k);
      ctx.quadraticCurveTo(0.01 * k, -0.11 * k, 0, -0.07 * k);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(-0.155 * k, -0.06 * k);
      ctx.lineTo(0.155 * k, -0.06 * k);
      ctx.lineTo(0.16 * k, -0.02 * k);
      ctx.lineTo(-0.16 * k, -0.02 * k);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, hex("#5e381b"), -0.16 * k, 0.16 * k);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-0.29 * k, -0.055 * k);
      ctx.quadraticCurveTo(-0.24 * k, 0.075 * k, 0, 0.018 * k);
      ctx.quadraticCurveTo(0.24 * k, 0.075 * k, 0.29 * k, -0.055 * k);
      ctx.quadraticCurveTo(0, 0.0, -0.29 * k, -0.055 * k);
      const top = ctx.createLinearGradient(-0.29 * k, 0, 0.29 * k, 0);
      top.addColorStop(0, tone(hide, 0.05));
      top.addColorStop(0.3, tone(hide, 0.25));
      top.addColorStop(1, tone(hide, -0.35));
      ctx.fillStyle = top;
      ctx.fill();
      edge(ctx, hide, k, 0.6);
      break;
    }
    case "bucket": {
      // Washed canvas: a sloping brim with rings of stitching.
      const canvas = hex("#5e8c76");
      ctx.beginPath();
      ctx.moveTo(-0.25 * k, 0);
      ctx.lineTo(-0.17 * k, -0.17 * k);
      ctx.quadraticCurveTo(0, -0.2 * k, 0.17 * k, -0.17 * k);
      ctx.lineTo(0.25 * k, 0);
      ctx.quadraticCurveTo(0, 0.05 * k, -0.25 * k, 0);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, canvas, -0.25 * k, 0.25 * k);
      ctx.fill();
      edge(ctx, canvas, k, 0.7);
      ctx.save();
      ctx.clip();
      ctx.setLineDash([0.014 * k, 0.01 * k]);
      ctx.strokeStyle = "rgba(240,240,225,0.5)";
      ctx.lineWidth = Math.max(0.5, 0.007 * k);
      for (const [y, w] of [[-0.02, 0.24], [-0.055, 0.2], [-0.12, 0.17]]) {
        ctx.beginPath();
        ctx.moveTo(-w * k, y * k);
        ctx.quadraticCurveTo(0, (y + 0.03) * k, w * k, y * k);
        ctx.stroke();
      }
      ctx.restore();
      ctx.strokeStyle = tone(canvas, -0.45, 0.7);
      ctx.lineWidth = Math.max(0.6, 0.01 * k);
      ctx.beginPath();
      ctx.moveTo(-0.19 * k, -0.075 * k);
      ctx.quadraticCurveTo(0, -0.04 * k, 0.19 * k, -0.075 * k);
      ctx.stroke();
      break;
    }
    case "boater": {
      // Woven straw: a criss-cross weave, a flat lid, a grosgrain ribbon.
      const straw = hex("#e2c47a");
      brim(ctx, straw, 0, 0, 0.25 * k, 0.04 * k, 0.01 * k);
      ctx.save();
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.25 * k, 0.04 * k, 0, 0, TAU);
      ctx.clip();
      ctx.globalAlpha *= 0.4;
      hatch(ctx, k, -0.26, 0.26, -0.05, 0.05, 0.016, 0.5, tone(straw, -0.45), 0.004);
      hatch(ctx, k, -0.26, 0.26, -0.05, 0.05, 0.016, -0.5, tone(straw, -0.45), 0.004);
      ctx.restore();
      ctx.beginPath();
      ctx.roundRect(-0.17 * k, -0.16 * k, 0.34 * k, 0.16 * k, 0.02 * k);
      ctx.fillStyle = sideFill(ctx, straw, -0.17 * k, 0.17 * k);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.globalAlpha *= 0.4;
      hatch(ctx, k, -0.18, 0.18, -0.17, 0.01, 0.016, 0.5, tone(straw, -0.45), 0.004);
      hatch(ctx, k, -0.18, 0.18, -0.17, 0.01, 0.016, -0.5, tone(straw, -0.45), 0.004);
      ctx.restore();
      ctx.beginPath();
      ctx.roundRect(-0.17 * k, -0.16 * k, 0.34 * k, 0.16 * k, 0.02 * k);
      edge(ctx, straw, k, 0.6);
      ctx.fillStyle = dropFill(ctx, straw, -0.18 * k, -0.14 * k, 0.35, 0.05);
      ctx.beginPath();
      ctx.ellipse(0, -0.16 * k, 0.17 * k, 0.02 * k, 0, 0, TAU);
      ctx.fill();
      ctx.fillStyle = sideFill(ctx, hex("#a2303c"), -0.17 * k, 0.17 * k);
      ctx.fillRect(-0.17 * k, -0.058 * k, 0.34 * k, 0.05 * k);
      ctx.strokeStyle = "rgba(0,0,0,0.25)";
      ctx.lineWidth = Math.max(0.4, 0.004 * k);
      for (let i = 0; i < 3; i += 1) {
        ctx.beginPath();
        ctx.moveTo(-0.17 * k, (-0.047 + i * 0.014) * k);
        ctx.lineTo(0.17 * k, (-0.047 + i * 0.014) * k);
        ctx.stroke();
      }
      break;
    }
    case "graduate": {
      // A mortarboard: the skull cap under a stiff board seen from above, a gold tassel swinging.
      const cloth = hex("#2e3346");
      ctx.beginPath();
      ctx.moveTo(-0.13 * k, 0);
      ctx.lineTo(-0.13 * k, -0.1 * k);
      ctx.lineTo(0.13 * k, -0.1 * k);
      ctx.lineTo(0.13 * k, 0);
      ctx.quadraticCurveTo(0, 0.02 * k, -0.13 * k, 0);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, cloth, -0.13 * k, 0.13 * k);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-0.27 * k, -0.13 * k);
      ctx.lineTo(0, -0.055 * k);
      ctx.lineTo(0.27 * k, -0.13 * k);
      ctx.lineTo(0.27 * k, -0.115 * k);
      ctx.lineTo(0, -0.04 * k);
      ctx.lineTo(-0.27 * k, -0.115 * k);
      ctx.closePath();
      ctx.fillStyle = tone(cloth, -0.5);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(-0.27 * k, -0.13 * k);
      ctx.lineTo(0, -0.21 * k);
      ctx.lineTo(0.27 * k, -0.13 * k);
      ctx.lineTo(0, -0.055 * k);
      ctx.closePath();
      const board = ctx.createLinearGradient(-0.2 * k, -0.2 * k, 0.2 * k, -0.06 * k);
      board.addColorStop(0, tone(cloth, 0.22));
      board.addColorStop(1, tone(cloth, -0.25));
      ctx.fillStyle = board;
      ctx.fill();
      edge(ctx, cloth, k, 0.7);
      const swing = f.still ? 0 : 0.012 * Math.sin(f.t * 2.1 + f.seed);
      ctx.strokeStyle = "#e9b93a";
      ctx.lineWidth = Math.max(0.8, 0.014 * k);
      ctx.beginPath();
      ctx.moveTo(0, -0.13 * k);
      ctx.lineTo(0.22 * k, -0.14 * k);
      ctx.quadraticCurveTo((0.225 + swing) * k, -0.08 * k, (0.22 + swing * 2) * k, -0.03 * k);
      ctx.stroke();
      ctx.fillStyle = sideFill(ctx, hex("#e9b93a"), (0.2 + swing * 2) * k, (0.24 + swing * 2) * k, 0.6);
      ctx.beginPath();
      ctx.moveTo((0.21 + swing * 2) * k, -0.035 * k);
      ctx.lineTo((0.23 + swing * 2) * k, -0.035 * k);
      ctx.lineTo((0.24 + swing * 2) * k, 0.025 * k);
      ctx.lineTo((0.2 + swing * 2) * k, 0.025 * k);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = domeFill(ctx, hex("#e9b93a"), 0, -0.13 * k, 0.014 * k, 0.01 * k, 0.6);
      ctx.beginPath();
      ctx.ellipse(0, -0.13 * k, 0.014 * k, 0.01 * k, 0, 0, TAU);
      ctx.fill();
      break;
    }
    case "aviator": {
      // A leather flying helmet with stitched seams and brass goggles pushed up on it.
      const hide = hex("#7d4a29");
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.2 * k, 0.17 * k, 0, Math.PI, TAU);
      ctx.lineTo(0.2 * k, 0.06 * k);
      ctx.lineTo(0.12 * k, 0.06 * k);
      ctx.lineTo(0.12 * k, 0);
      ctx.lineTo(-0.12 * k, 0);
      ctx.lineTo(-0.12 * k, 0.06 * k);
      ctx.lineTo(-0.2 * k, 0.06 * k);
      ctx.closePath();
      ctx.fillStyle = domeFill(ctx, hide, 0, -0.06 * k, 0.2 * k, 0.14 * k, 0.2);
      ctx.fill();
      edge(ctx, hide, k, 0.7);
      ctx.save();
      ctx.clip();
      ctx.setLineDash([0.012 * k, 0.01 * k]);
      ctx.strokeStyle = tone(hide, 0.35, 0.55);
      ctx.lineWidth = Math.max(0.5, 0.006 * k);
      ctx.beginPath();
      ctx.moveTo(0, -0.17 * k);
      ctx.lineTo(0, 0);
      ctx.moveTo(-0.17 * k, -0.01 * k);
      ctx.quadraticCurveTo(-0.15 * k, -0.15 * k, -0.02 * k, -0.17 * k);
      ctx.moveTo(0.17 * k, -0.01 * k);
      ctx.quadraticCurveTo(0.15 * k, -0.15 * k, 0.02 * k, -0.17 * k);
      ctx.stroke();
      ctx.restore();
      ctx.strokeStyle = "#3a2414";
      ctx.lineWidth = Math.max(0.8, 0.03 * k);
      ctx.beginPath();
      ctx.moveTo(-0.2 * k, -0.075 * k);
      ctx.quadraticCurveTo(0, -0.105 * k, 0.2 * k, -0.075 * k);
      ctx.stroke();
      for (const x of [-0.085, 0.085]) {
        const brass = hex("#c9a45c");
        ctx.fillStyle = sideFill(ctx, brass, (x - 0.07) * k, (x + 0.07) * k, 0.8);
        ctx.beginPath();
        ctx.arc(x * k, -0.085 * k, 0.07 * k, 0, TAU);
        ctx.fill();
        const lens = ctx.createLinearGradient((x - 0.05) * k, -0.135 * k, (x + 0.05) * k, -0.035 * k);
        lens.addColorStop(0, "#d4f1f6");
        lens.addColorStop(0.45, "#7fb9c8");
        lens.addColorStop(1, "#2f5562");
        ctx.fillStyle = lens;
        ctx.beginPath();
        ctx.arc(x * k, -0.085 * k, 0.052 * k, 0, TAU);
        ctx.fill();
        glint(ctx, (x - 0.02) * k, -0.105 * k, 0.022 * k, 0.012 * k, 0.9, -0.6);
      }
      break;
    }
    case "flower": {
      // A flower tucked on top: petals cupped toward the middle, a seeded center, one leaf.
      const petal = hex("#e8608f");
      ctx.fillStyle = "#3f8a3a";
      ctx.beginPath();
      ctx.ellipse(0.1 * k, -0.06 * k, 0.07 * k, 0.025 * k, -0.5, 0, TAU);
      ctx.fill();
      for (let i = 0; i < 5; i += 1) {
        const a = (i * TAU) / 5;
        const x = Math.sin(a) * 0.09 * k;
        const y = (-0.14 + Math.cos(a) * 0.09) * k;
        const g = ctx.createRadialGradient(0, -0.14 * k, 0.02 * k, x, y, 0.1 * k);
        g.addColorStop(0, tone(petal, -0.35));
        g.addColorStop(0.55, tone(petal, 0.12));
        g.addColorStop(1, tone(petal, 0.35));
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.ellipse(x, y, 0.065 * k, 0.085 * k, -a, 0, TAU);
        ctx.fill();
        ctx.strokeStyle = tone(petal, -0.4, 0.5);
        ctx.lineWidth = Math.max(0.5, 0.006 * k);
        ctx.stroke();
      }
      ctx.fillStyle = domeFill(ctx, hex("#f2c230"), 0, -0.14 * k, 0.055 * k, 0.055 * k);
      ctx.beginPath();
      ctx.arc(0, -0.14 * k, 0.055 * k, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "rgba(120,70,0,0.55)";
      for (let i = 0; i < 7; i += 1) {
        const a = i * 2.4;
        const r = 0.028 * Math.sqrt((i + 0.5) / 7);
        ctx.beginPath();
        ctx.arc(Math.cos(a) * r * k, (-0.14 + Math.sin(a) * r) * k, 0.006 * k, 0, TAU);
        ctx.fill();
      }
      break;
    }
    case "halo": {
      // A ring of light: a warm glow around a gold band with a hot core.
      ctx.save();
      ctx.translate(0, -0.14 * k);
      ctx.scale(1, 0.055 / 0.19);
      const glow = ctx.createRadialGradient(0, 0, 0.13 * k, 0, 0, 0.27 * k);
      glow.addColorStop(0, "rgba(255,220,120,0)");
      glow.addColorStop(0.35, "rgba(255,220,120,0.4)");
      glow.addColorStop(1, "rgba(255,220,120,0)");
      ctx.fillStyle = glow;
      ctx.beginPath();
      ctx.arc(0, 0, 0.27 * k, 0, TAU);
      ctx.fill();
      ctx.restore();
      ctx.strokeStyle = "#d8961b";
      ctx.lineWidth = Math.max(1.2, 0.042 * k);
      ctx.beginPath();
      ctx.ellipse(0, -0.14 * k, 0.19 * k, 0.055 * k, 0, 0, TAU);
      ctx.stroke();
      ctx.strokeStyle = "#ffe48a";
      ctx.lineWidth = Math.max(0.8, 0.02 * k);
      ctx.stroke();
      ctx.strokeStyle = "rgba(255,255,240,0.95)";
      ctx.lineWidth = Math.max(0.5, 0.008 * k);
      ctx.beginPath();
      ctx.ellipse(0, -0.14 * k, 0.19 * k, 0.055 * k, 0, Math.PI * 1.05, Math.PI * 1.6);
      ctx.stroke();
      break;
    }
    case "propeller": {
      // A beanie in four colored panels with a spinning propeller.
      const red = hex("#df4a40");
      const yellow = hex("#f2c03a");
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.19 * k, 0.15 * k, 0, Math.PI, TAU);
      ctx.closePath();
      ctx.fillStyle = domeFill(ctx, red, 0, -0.07 * k, 0.19 * k, 0.1 * k, 0.3);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.beginPath();
      ctx.moveTo(0, -0.16 * k);
      ctx.lineTo(0, 0.01 * k);
      ctx.lineTo(0.2 * k, 0.01 * k);
      ctx.lineTo(0.2 * k, -0.16 * k);
      ctx.closePath();
      ctx.fillStyle = domeFill(ctx, yellow, 0.06 * k, -0.07 * k, 0.16 * k, 0.1 * k, 0.3);
      ctx.fill();
      ctx.restore();
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.19 * k, 0.15 * k, 0, Math.PI, TAU);
      ctx.closePath();
      edge(ctx, red, k, 0.6);
      const turn = f.still ? 0.6 : f.t * 9 + f.seed;
      ctx.fillStyle = sideFill(ctx, hex("#9aa0aa"), -0.012 * k, 0.012 * k, 1);
      ctx.fillRect(-0.01 * k, -0.225 * k, 0.02 * k, 0.085 * k);
      const spread = Math.abs(Math.cos(turn));
      ctx.fillStyle = "rgba(77,178,223,0.18)";
      ctx.beginPath();
      ctx.ellipse(0, -0.23 * k, 0.19 * k, 0.04 * k, 0, 0, TAU);
      ctx.fill();
      for (const side of [-1, 1]) {
        ctx.fillStyle = domeFill(ctx, hex("#4db2df"), side * 0.09 * spread * k, -0.23 * k, 0.09 * k, 0.02 * k, 0.5);
        ctx.beginPath();
        ctx.ellipse(side * 0.09 * spread * k, -0.23 * k, Math.max(0.01, 0.09 * spread) * k, 0.022 * k, side * 0.15, 0, TAU);
        ctx.fill();
        edge(ctx, hex("#4db2df"), k);
      }
      ctx.fillStyle = domeFill(ctx, hex("#e94f46"), 0, -0.235 * k, 0.018 * k, 0.014 * k, 0.6);
      ctx.beginPath();
      ctx.ellipse(0, -0.235 * k, 0.018 * k, 0.014 * k, 0, 0, TAU);
      ctx.fill();
      break;
    }
    case "witch": {
      // Worn black felt: a crumpled bent tip, a wide brim, an orange band with a brass buckle.
      const felt = hex("#241b38");
      brim(ctx, felt, 0, 0, 0.28 * k, 0.05 * k, 0.014 * k);
      ctx.beginPath();
      ctx.moveTo(-0.15 * k, -0.01 * k);
      ctx.quadraticCurveTo(-0.08 * k, -0.25 * k, 0.02 * k, -0.42 * k);
      ctx.quadraticCurveTo(0.12 * k, -0.5 * k, 0.2 * k, -0.44 * k);
      ctx.quadraticCurveTo(0.08 * k, -0.36 * k, 0.07 * k, -0.24 * k);
      ctx.quadraticCurveTo(0.1 * k, -0.1 * k, 0.15 * k, -0.01 * k);
      ctx.quadraticCurveTo(0, 0.015 * k, -0.15 * k, -0.01 * k);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, felt, -0.15 * k, 0.15 * k);
      ctx.fill();
      ctx.strokeStyle = "rgba(190,165,245,0.8)";
      ctx.lineWidth = Math.max(0.8, 0.014 * k);
      ctx.stroke();
      ctx.strokeStyle = "rgba(0,0,0,0.35)";
      ctx.beginPath();
      ctx.moveTo(-0.03 * k, -0.3 * k);
      ctx.quadraticCurveTo(0.02 * k, -0.33 * k, 0.07 * k, -0.3 * k);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(-0.15 * k, -0.01 * k);
      ctx.lineTo(0.15 * k, -0.01 * k);
      ctx.lineTo(0.135 * k, -0.065 * k);
      ctx.lineTo(-0.13 * k, -0.065 * k);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, hex("#e2702a"), -0.15 * k, 0.15 * k);
      ctx.fill();
      ctx.strokeStyle = sideFill(ctx, hex("#e7c24a"), -0.03 * k, 0.03 * k, 1);
      ctx.lineWidth = Math.max(0.8, 0.015 * k);
      ctx.strokeRect(-0.03 * k, -0.06 * k, 0.06 * k, 0.045 * k);
      break;
    }
    case "horns": {
      // Glossy devil horns, ridged near the root.
      const horn = hex("#c9203a");
      for (const side of [-1, 1]) {
        ctx.beginPath();
        ctx.moveTo(side * 0.06 * k, 0.02 * k);
        ctx.quadraticCurveTo(side * 0.07 * k, -0.12 * k, side * 0.17 * k, -0.2 * k);
        ctx.quadraticCurveTo(side * 0.14 * k, -0.08 * k, side * 0.15 * k, 0.03 * k);
        ctx.closePath();
        ctx.fillStyle = sideFill(ctx, horn, side < 0 ? -0.17 * k : 0.05 * k, side < 0 ? -0.05 * k : 0.17 * k, 0.8);
        ctx.fill();
        edge(ctx, horn, k, 0.7);
        ctx.save();
        ctx.clip();
        ctx.strokeStyle = tone(horn, -0.5, 0.5);
        ctx.lineWidth = Math.max(0.5, 0.007 * k);
        for (const y of [-0.01, -0.04, -0.07]) {
          ctx.beginPath();
          ctx.moveTo(side * 0.05 * k, y * k);
          ctx.quadraticCurveTo(side * 0.11 * k, (y + 0.02) * k, side * 0.17 * k, y * k);
          ctx.stroke();
        }
        ctx.restore();
        glint(ctx, side * 0.095 * k, -0.1 * k, 0.008 * k, 0.04 * k, 0.75, side * 0.5);
      }
      break;
    }
    case "pumpkin": {
      // A little pumpkin: ribbed lobes, a dry twisted stem, a curling vine.
      const rind = hex("#e2701a");
      for (const x of [-0.09, 0.09, -0.045, 0.045, 0]) {
        ctx.fillStyle = domeFill(ctx, rind, x * k, -0.1 * k, 0.085 * k, 0.1 * k, 0.2);
        ctx.beginPath();
        ctx.ellipse(x * k, -0.1 * k, (x === 0 ? 0.075 : 0.08) * k, 0.1 * k, 0, 0, TAU);
        ctx.fill();
        ctx.strokeStyle = tone(rind, -0.5, 0.45);
        ctx.lineWidth = Math.max(0.5, 0.007 * k);
        ctx.stroke();
      }
      ctx.fillStyle = sideFill(ctx, hex("#5b6b2a"), -0.018 * k, 0.018 * k);
      ctx.beginPath();
      ctx.moveTo(-0.016 * k, -0.19 * k);
      ctx.lineTo(-0.012 * k, -0.25 * k);
      ctx.lineTo(0.016 * k, -0.255 * k);
      ctx.lineTo(0.018 * k, -0.19 * k);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "#3f7a2a";
      ctx.lineWidth = Math.max(0.8, 0.01 * k);
      ctx.beginPath();
      ctx.moveTo(0.01 * k, -0.22 * k);
      ctx.bezierCurveTo(0.08 * k, -0.3 * k, 0.12 * k, -0.18 * k, 0.07 * k, -0.2 * k);
      ctx.stroke();
      break;
    }
    case "santa": {
      // Red velvet flopping over to one side, a thick fur trim and a fluffy pompom.
      const velvet = hex("#c8202e");
      ctx.beginPath();
      ctx.moveTo(-0.17 * k, -0.02 * k);
      ctx.quadraticCurveTo(-0.08 * k, -0.34 * k, 0.12 * k, -0.3 * k);
      ctx.quadraticCurveTo(0.24 * k, -0.27 * k, 0.26 * k, -0.12 * k);
      ctx.quadraticCurveTo(0.14 * k, -0.18 * k, 0.17 * k, -0.02 * k);
      ctx.closePath();
      const g = ctx.createLinearGradient(-0.17 * k, -0.3 * k, 0.2 * k, 0);
      g.addColorStop(0, tone(velvet, 0.18));
      g.addColorStop(0.35, tone(velvet, 0.02));
      g.addColorStop(1, tone(velvet, -0.5));
      ctx.fillStyle = g;
      ctx.fill();
      ctx.strokeStyle = tone(velvet, -0.4, 0.5);
      ctx.lineWidth = Math.max(0.5, 0.008 * k);
      ctx.beginPath();
      ctx.moveTo(0.02 * k, -0.08 * k);
      ctx.quadraticCurveTo(0.12 * k, -0.2 * k, 0.2 * k, -0.18 * k);
      ctx.stroke();
      const fur = hex("#f6f3ee");
      // Outline the tufts first; the following fills hide their overlapping seams.
      for (let i = 0; i <= 10; i += 1) {
        const x = (-0.19 + i * 0.038) * k;
        const y = (-0.02 + 0.006 * Math.sin(i * 2.3)) * k;
        const r = (0.036 + 0.006 * Math.sin(i * 1.7)) * k;
        ctx.beginPath();
        ctx.arc(x, y, r, 0, TAU);
        edge(ctx, fur, k);
      }
      for (let i = 0; i <= 10; i += 1) {
        const x = (-0.19 + i * 0.038) * k;
        const y = (-0.02 + 0.006 * Math.sin(i * 2.3)) * k;
        const r = (0.036 + 0.006 * Math.sin(i * 1.7)) * k;
        ctx.fillStyle = domeFill(ctx, fur, x, y, r, r);
        ctx.beginPath();
        ctx.arc(x, y, r, 0, TAU);
        ctx.fill();
      }
      fluff(ctx, fur, 0.26 * k, -0.1 * k, 0.05 * k, 1.3);
      break;
    }
    case "antlers": {
      // Velvet antlers: each tine drawn dark, then lit along its upper edge.
      const draw = (width: number, dx: number, dy: number) => {
        ctx.lineWidth = width * k;
        for (const side of [-1, 1]) {
          ctx.beginPath();
          ctx.moveTo((side * 0.08 + dx) * k, dy * k);
          ctx.quadraticCurveTo((side * 0.1 + dx) * k, (-0.15 + dy) * k, (side * 0.2 + dx) * k, (-0.28 + dy) * k);
          ctx.moveTo((side * 0.11 + dx) * k, (-0.12 + dy) * k);
          ctx.lineTo((side * 0.2 + dx) * k, (-0.15 + dy) * k);
          ctx.moveTo((side * 0.15 + dx) * k, (-0.2 + dy) * k);
          ctx.lineTo((side * 0.13 + dx) * k, (-0.3 + dy) * k);
          ctx.stroke();
        }
      };
      ctx.strokeStyle = tone(WOOD, -0.4);
      draw(0.04, 0.004, 0.004);
      ctx.strokeStyle = tone(WOOD, 0.05);
      draw(0.032, 0, 0);
      ctx.strokeStyle = tone(WOOD, 0.4, 0.7);
      draw(0.01, -0.007, -0.004);
      break;
    }
    case "elf": {
      // Green felt cone, a red cuff, a little gold bell at the tip.
      const felt = hex("#1f944a");
      ctx.beginPath();
      ctx.moveTo(-0.16 * k, -0.02 * k);
      ctx.quadraticCurveTo(-0.02 * k, -0.2 * k, 0.05 * k, -0.42 * k);
      ctx.quadraticCurveTo(0.1 * k, -0.2 * k, 0.16 * k, -0.02 * k);
      ctx.closePath();
      ctx.fillStyle = sideFill(ctx, felt, -0.16 * k, 0.16 * k);
      ctx.fill();
      edge(ctx, felt, k, 0.6);
      ctx.beginPath();
      ctx.roundRect(-0.18 * k, -0.065 * k, 0.36 * k, 0.07 * k, 0.03 * k);
      ctx.fillStyle = sideFill(ctx, hex("#c8202e"), -0.18 * k, 0.18 * k);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.strokeStyle = "rgba(0,0,0,0.25)";
      ctx.lineWidth = Math.max(0.5, 0.008 * k);
      for (let i = -8; i <= 8; i += 1) {
        ctx.beginPath();
        ctx.moveTo(i * 0.022 * k, -0.065 * k);
        ctx.lineTo(i * 0.022 * k, 0.005 * k);
        ctx.stroke();
      }
      ctx.restore();
      const bell = hex("#e8b830");
      ctx.fillStyle = domeFill(ctx, bell, 0.05 * k, -0.43 * k, 0.032 * k, 0.032 * k, 0.9);
      ctx.beginPath();
      ctx.arc(0.05 * k, -0.43 * k, 0.032 * k, 0, TAU);
      ctx.fill();
      ctx.strokeStyle = "rgba(80,50,0,0.7)";
      ctx.lineWidth = Math.max(0.5, 0.007 * k);
      ctx.beginPath();
      ctx.moveTo(0.032 * k, -0.425 * k);
      ctx.lineTo(0.068 * k, -0.425 * k);
      ctx.stroke();
      break;
    }
  }
}
