---
name: mascot-creation
description: "Make or change a Kollab mascot: a hat for an agent's gem, a 2D character, or a 3D character with a matching hat. Use when someone asks for a new look, mascot, character, avatar or hat for an agent. Copies a starter, edits it to the brief, builds it, checks it and installs it with `kollab --mascot`."
---

# Mascot creation

A mascot package is a folder of JSON manifests plus their files (a poster PNG, GLB models). You copy a starter,
change it to what the person asked for, check and install it, and tell them where to pick it.

The person's own guide to the same steps is [Make Your Own Mascot](https://github.com/kollaborai/kollab/blob/main/docs/guides/make-your-own-mascot.md).

## 1. Pick a starter

| Ask | Starter | Needs |
|---|---|---|
| A hat for the agent's gem | `hamburger-hat` | nothing: one JSON file of shapes |
| A flat, cartoon character | `puddle` | Python 3 for the poster |
| A 3D character (and its own hat) | `clay-walker` | Node.js and npm to build the models, Python 3 for the poster |

Pick the smallest one that fits. Ask one question only if the brief could mean either a hat or a character.

## 2. Copy it

The folder name becomes the ID (`local.<folder name>`): it starts with a letter, has lowercase letters, digits and dashes, and is at most 40 characters.

```sh
kollab --mascot new puddle ~/kollab-mascots/sprout
cd ~/kollab-mascots/sprout
git init -q && git add -A && git commit -qm "Start from the puddle starter"
```

The starter initializes a git repository when git is available; the command above also initializes it if needed. Every ID, file name and script reference is already renamed. Set `label` (1 to 80 characters, Title Case) in
each manifest to the name the person will see.

## 3. Change it to the brief

Rules every manifest follows (anything else is refused at install):

- Strict JSON, `schemaVersion: 1`. No unknown keys, no duplicate keys, no comments.
- Colors are `#RRGGBB` or `#RRGGBBAA`. Shapes: `ellipse` (cx, cy, rx, ry), `roundedRect` (x, y, width, height,
  radius), `polygon` (3 to 32 `points`). At most 64 shapes per pose or frame. Later shapes draw on top.

Gem hat (`kind: part`, `slot: headwear`, `profile: gem.crown.v1`, `visual.format: overlay2d`):

- Coordinates are relative to the top of the gem: x across, y down, so a hat is drawn at negative y. Keep x
  inside about -0.22 to 0.22 and the hat within about 0.3 tall; the starter's burger is the size to copy.
- `visual.fit`: `band`, `fit` and `rise` in (0, 1] place and scale it on every gem shape; `coat` is `perch`
  (sits on fur and hair) or `press` (pushes into it). Start from the starter's values.

2D character (`kind: character`, `visual.format: frames2d`):

- Coordinates are in a 1 by 1 box: (0, 0) top left, (1, 1) bottom right. Keep the body inside 0.15 to 0.85.
- `activities` holds `idle` (required), and any of `thinking`, `speaking`, `working`, `typing`, `reading`,
  `searching`, `messaging`, `tasking`, `waiting`, `dreaming`, `dance`, `booting`, `error`, `offline`. A missing
  activity plays `idle`; `typing`, `reading`, `searching`, `messaging` and `tasking` play `working` first if it is
  there. A missing `offline` activity shows the poster
  when the agent is offline. Each has `loop` and 1 to 60 `frames`; each frame has
  `durationMs` (33 to 2000) and `shapes`, at most 30 seconds per activity.
- `anchors` per frame (`[x, y, rotation, scale]`) move the hat slot; a frame without one keeps the last anchor set earlier in its activity, else
  `defaultAnchors`.
- `poster.png` is the still shown in lists: edit the `ellipse(...)` calls in `draw-poster.py` (pixel
  coordinates in a 512 by 512 image, so 512 times the manifest's numbers) to match the `idle` first frame, then
  run `python3 draw-poster.py poster.png`.

3D character (`visual.format: gltf`):

- Edit `author.mjs` and `clay.mjs` (Three.js) for the body, colors, hat and clips, then
  `npm install && npm run build`. The build writes `body.glb`, `headwear.glb` and `poster.png`, and fails if a
  clip leaves the manifest's `frame` box.
- `activities` maps each activity to a clip name in `body.glb`. Every clip it names must exist. Keep the node
  named `Headwear` if the character has a hat slot; the hat GLB's origin sits on it.
- Limits: 8 MiB per GLB, 50,000 triangles, clips up to 20 seconds, PNG or JPEG textures embedded in the GLB. The only allowed glTF extension is `KHR_materials_unlit`; Three.js exports `KHR_materials_emissive_strength` when `emissiveIntensity` is not 1, so keep it at 1. Give every named node a unique name; naming two meshes `Eye` will fail.

## 4. Check and install

```sh
kollab --mascot install ~/kollab-mascots/sprout
```

It checks the package with the same rules the app uses and adds it to `~/.kollab/mascots/`. A refusal names the
file, the problem and the field, for example `local.sprout.json: invalid_duration at
visual.activities.idle.frames[0].durationMs`: fix that field and run it again. A refusal at schema means the file's shape is wrong (a missing, extra or
mistyped field): compare it with the starter's JSON. Running it again after a change
replaces the installed copy. Commit after each install that works.

## 5. Tell the person where it is

- A character: Agent Settings, Appearance, Avatar tab, under Installed.
- A gem hat: Agent Settings, Appearance, Hat tab, under Installed.
- The app picks up the change when Appearance is opened again.
- To remove it, delete its manifest from `~/.kollab/mascots/characters/` or `parts/`, then its
  `~/.kollab/mascots/assets/<id>/` folder.
