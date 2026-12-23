# Mascot reference examples

Copyable packages for the mascot library. The contract is `docs/specs/mascot-extension-system.md`.

- `hamburger-hat/local.hamburger-hat.json`: a one-file gem hat (`gem.crown.v1`, `overlay2d`).
- `clay-walker/`: a 3D character (`body.glb`, `poster.png`, `local.clay-walker.json`) with a matching rigid hat
  (`headwear.glb`, `local.clay-walker-headwear.json`) worn at its `Headwear` anchor. The character walks and
  changes expression by named clips: Stroll, Think, Talk, Work, Startled and Rest.
- `puddle/`: a data-only 2D character drawn from shapes, with a headwear anchor that moves by frame.

## Installing one by hand

`kollab --mascot install <folder>` checks a package folder and installs it; `kollab --mascot new <starter>
<folder>` copies one of these as a starting point (`docs/guides/make-your-own-mascot.md`). By hand:

Copy each definition into the engine's library and its files into the item's asset folder; the engine lists the
item at `GET /agents/mascots` on its next read:

```text
~/.kollab/mascots/characters/local.clay-walker.json
~/.kollab/mascots/assets/local.clay-walker/body.glb
~/.kollab/mascots/assets/local.clay-walker/poster.png
~/.kollab/mascots/parts/local.clay-walker-headwear.json
~/.kollab/mascots/assets/local.clay-walker-headwear/headwear.glb
```

## Rebuilding the art

The packages hold data only; the authoring code never runs inside Kollab.

- Clay Walker: in `clay-walker/`, `npm install` (Three.js `0.187.0`, authoring only) then `npm run build`
  regenerates `body.glb` and `headwear.glb` from `author.mjs` and `clay.mjs`, checks every clip stays inside the
  manifest's `frame`, and runs `draw-poster.py` to render `poster.png` from `body.glb` (standard library only).
- Puddle: `python3 draw-poster.py poster.png` in `puddle/` draws its still.
