# Mascot extension system

Issue: #1674 (delivery issues #2628 to #2632; install and authoring in #2144)  
Status: Approved  
Owner: Web UI and engine maintainers  
Priority score: 5 | Blocks go-live: no

## Problem
Every new hat, eye style or coat for the gem mascot needs a frontend code change, and the avatar contract has
no way to select an independently authored animated character. People who want an agent that looks like
something other than a gem can only use a picture, an emoji or initials.

## Goal and non-goals
Goal: a person installs a wearable or a fully animated character as files in the engine's mascot library and
picks it in Agent Settings → Appearance, on an installed Kollab, without rebuilding the app. Two reference
workflows must work: a one-file hat for the gem (Hamburger Hat), and a different character that walks, changes
expression with agent activity and wears a hat made for its rig (Clay Walker with its Flat Cap).

Non-goals: a marketplace, payments, publishing, automatic device sync, project-folder discovery, and
user-supplied renderer code. Installing from Apps and the authoring skill are #2144.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 to 5 | 5 | Agents can look like anything, not only a gem |
| Reach | 1 to 5 | 3 | Every user sees avatars; fewer change them weekly |
| Confidence | 1 to 3 | 2 | Asked for by the maintainer; no user data yet |
| Effort | 1 to 8 | 5 | Engine catalog, renderer host, picker, persistence |
| Upkeep | 0 to 2 | 1 | Schema and renderer stay in step |

Priority score = 5 x 3 x 2 / (5 + 1) = 5.

## User experience
1. The person installs a package from Apps (Mascots section, #2634) or by copying files into `~/.kollab/mascots/`.
2. They open an agent's Agent Settings → Appearance. Opening it reloads the engine's catalog.
3. Avatar tab: the built-in tiles (Roster, Gem, Initials, Emoji, Picture), then an Installed row with one tile
   per installed character, then Get More (opens Apps) and "Or ask <agent> to design one with you."
4. Picking a character swaps the preview to it. The tabs become Avatar plus one tab per slot the character
   offers (Hat for `headwear`). The gem-only tabs (Shape, Eyes, Hair, Aura, Color) and Random Look hide; the
   preview keeps its height so the editor does not move.
5. Hat tab for a character: None, then the installed hats that fit its slot. Each installed hat that does not fit
   is named on its own line: "Hamburger Hat fits the Roster look only." A saved hat that is no longer installed,
   or no longer fits, is not shown as None: "<name> isn't installed on this computer, so <character> shows no hat.
   Pick another one or None." Saving keeps it, so it returns if it is reinstalled.
6. Hat tab for the gem: the built-in groups as today, then an Installed group with installed gem hats. A saved
   installed hat that is gone or no longer fits is named the same way: "<name> isn't installed on this computer,
   so <agent> wears the hat picked below. Pick another one." The chips mark the built-in hat the gem wears instead.
7. Save stores the pick; every place the agent's avatar shows uses it.

Loading: catalog tiles show their poster; the preview shows the poster until the model is ready. Empty: with
nothing installed, the Installed row is omitted and Get More stays. Failure: a package that fails validation is
listed under Installed as "<file> couldn't load: <reason>"; a saved pick that is no longer installed shows
"<name> isn't installed on this computer, so <agent> shows its roster look. Pick another avatar below, or use Get
More to reinstall it."

Remote budget over PhoneLink: one catalog request (`GET /agents/mascots`, a few KiB of JSON) when Appearance
opens and once at startup, then one request per poster or model actually shown (posters at most 512 KiB, models
at most 8 MiB, cached privately by revision). Nothing polls.

Accessibility: tiles and chips are buttons with `aria-pressed`; posters carry the item label as alt text; the
missing-pick notice uses `role="status"`; reduced motion always uses stills.

## Surfaces
- Web UI at 1280, 820 and 390 px: Agent Settings → Appearance (Avatar and Hat tabs), and every avatar consumer
  (Welcome, composer, chat rows, sidebar, pickers, Studio identity rows, headshots).
- Phone over PhoneLink: same web UI; same budget as above.
- TUI, CLI flags, slash commands, pipe mode: N/A, the TUI draws no avatars.
- Desktop app and mobile wrappers: they host the same web UI; no native change.
- Agents and the hub: rosters may name a mascot avatar (`{"kind": "mascot", "id": ...}`); the authoring skill is
  #2144.
- Engine routes: `GET /agents/mascots`, `GET /agents/mascots/{id}/{revision}/{role}`, and the appearance routes
  below. No new hook events.

## What people see
Labels: "Installed", "Get More", "Or ask <agent> to design one with you.", "None", "<hat> fits <owner> only.",
"No installed hat fits <owner> yet.", and the missing-pick notice above.

Approved picker screens (prototype on sample data, 2026-12-06): `docs/specs/mascot-extension-system/`.
Installed-app proof on 0.31.0 (wheels built from main, real Chrome; recorded on #1674): `docs/specs/mascot-extension-system/installed-proof/`.

| Screen | 1280 px | 390 px |
|---|---|---|
| Avatar tab with installed characters | ![](mascot-extension-system/1280-a-avatar-tab.png) | ![](mascot-extension-system/390-a-avatar-tab.png) |
| Gem wearing an installed hat | ![](mascot-extension-system/1280-b-gem-hamburger-hat.png) | ![](mascot-extension-system/390-b-gem-hamburger-hat.png) |
| Clay Walker picked | ![](mascot-extension-system/1280-c-clay-walker-avatar.png) | ![](mascot-extension-system/390-c-clay-walker-avatar.png) |
| Clay Walker wearing its Flat Cap | ![](mascot-extension-system/1280-d-clay-walker-hat.png) | ![](mascot-extension-system/390-d-clay-walker-hat.png) |
| Saved pick no longer installed | ![](mascot-extension-system/1280-e-missing-pick.png) | ![](mascot-extension-system/390-e-missing-pick.png) |

## Contract

### Library layout
The root is `get_config_directory() / "mascots"` (default `~/.kollab/mascots/`):

```text
parts/local.hamburger-hat.json
parts/local.clay-walker-headwear.json
characters/local.clay-walker.json
assets/local.clay-walker/body.glb
assets/local.clay-walker/poster.png
assets/local.clay-walker-headwear/headwear.glb
```

One definition file per part or character, named `<id>.json`. IDs are lowercase dotted slugs with two or more
segments, at most 64 characters. `kollab.*` is reserved for bundled items; `local.*` items cannot shadow them.
Binary payloads live in `assets/<id>/` as safe basenames. A replacement at the same ID is an update; publish new
asset filenames first and rename the manifest last.

### Manifests
Strict UTF-8 JSON, `schemaVersion: 1`, unknown and duplicate keys rejected. Common fields: `schemaVersion`,
`kind` (`part` or `character`), `id`, `label` (1 to 80 characters).

- Part: `slot` (face, eyes, hair, fur, headwear, eyewear, clothing, hands), `profile`, and `visual` by format:
  `overlay2d` (bounded primitive draw lists per pose), `mesh3d` (`model`: a GLB with its origin at the slot
  anchor), `skinnedMesh3d` (`model` matching the character's named skin), `coat`.
- Character: `poster`, `visual.format` `gltf` (`model`, `frame` box, `activities` map of clip and loop) or
  `frames2d` (frames of primitives with `durationMs` 33 to 2,000, anchors per frame (a frame without one keeps the last set earlier in its sequence, else `defaultAnchors`), at most 60 frames and 30 s per
  sequence), and optional `slots` (slot to `profile`, `format`, `anchor` or `skin`, and `layer` for 2D). A `gltf` character's slots take `mesh3d` or `skinnedMesh3d` parts and a `frames2d` character's take `overlay2d`, the formats each renderer draws.
- Gem headwear uses profile `gem.crown.v1` with an `overlay2d` visual and `fit` (`band`, `fit`, `rise` in (0, 1],
  `coat` `perch` or `press`).
- `overlay2d` primitives: `ellipse` (cx, cy, rx, ry), `roundedRect` (x, y, width, height, radius), `polygon` (3 to
  32 points), six- or eight-digit hex fill, coordinates in [-2, 2], lengths in (0, 2] (a corner radius in [0, 2]),
  at most 64 per pose.

The examples in `bundles/mascots/examples/` are the reference packages and pass the validator.

### Engine routes (`packages/kollabor-engine/src/kollabor_engine/routes/agents.py`)
- `GET /agents/mascots` → `{catalogRevision, items, errors}`. Each item is the normalized manifest plus `source`
  (`local` or `bundled`), `revision` (SHA-256 of the manifest and its asset bytes) and, for an item with files,
  `assets` (role → URL); an item drawn only from its manifest, such as an `overlay2d` hat, has no `assets`.
  Each error is `{file, code, field}` with a basename, never a full path. `catalogRevision` covers every published
  item (its `source` included) and the errors, so a package that starts or stops failing, or moves between the
  local and bundled libraries, changes it.
- `GET /agents/mascots/{id}/{revision}/{role}` → the validated bytes of `model` or `poster` from the snapshot
  that listed them, with `X-Content-Type-Options: nosniff` and private caching. A revision that is no longer
  current returns 404; the client refreshes the catalog at most once and retries.
- Both routes sit behind the engine's existing authentication. No route accepts a filesystem path or a URL from
  a manifest.

### Validation (`packages/kollabor-engine/src/kollabor_engine/mascots/catalog.py`)
Regular files only, no symlinks or reparse points from the library folder down to each file (the library folder
itself included; folders above it, such as a moved home or config folder, may be links), read
through opened handles that never wait on a pipe, with size checks on the bytes used. Every glTF activity names a
clip. PNG posters and textures are read chunk by chunk with checksums through IEND, and their image data must
inflate to exactly the scanlines the header promises; JPEGs need a scan with coded data and an end marker. Caps: 256 entries, 256 KiB per manifest, 8 MiB per GLB, 512 KiB and 512x512 per poster, 1024x1024
per embedded texture,
64 MiB of assets per catalog. GLB: only `KHR_materials_unlit` is allowed as a glTF extension; Three.js exports
`KHR_materials_emissive_strength` when `emissiveIntensity` is not 1. Named nodes must have unique names; naming
two meshes `Eye` will fail. One internal BIN chunk, embedded PNG or JPEG textures only, no buffer or image
URIs, every mesh attribute, material, texture and skeleton reference naming something that exists, vertex attributes
with the accessor type, component type, normalization and vertex count glTF 2.0 gives them, one set of four bone
influences (`JOINTS_0` and `WEIGHTS_0`) on every primitive of a skinned node with joint indices inside its
skin, triangle indices that are unsigned integers naming the primitive's own vertices in whole triangles, accessors
on their component boundary, declared POSITION bounds that match the vertices (morph target POSITION bounds are
required), morph targets (POSITION, NORMAL and COLOR_0, the ones three.js loads) moving the same vertices with mesh
weights for each target, unit node rotations and animation rotation keyframes, buffer view strides from 4 to
252 bytes in multiples of 4 used only by vertex attributes, keyframe
values shaped for their path and counted per keyframe (per target for weights), one channel per node property,
non-empty anchor names, dense (not sparse) inverse bind matrices, nodes forming
trees (one parent each, scene roots listed once), sparse accessors whose views hold their counts and whose indices
rise inside the accessor, one scene of mesh and skeleton nodes, unique clip and anchor names, bounded triangles (counted for every
node that draws a mesh), nodes, joints, clips and keyframes (times read from the binary data, not the declared
bounds). Strings that cannot be written as UTF-8 make the file invalid. One invalid entry never hides the valid ones,
and every scanned entry that fails keeps its diagnostic. The engine checks structure, references and budgets; it
does not decode pixels or draw meshes.

### Appearance (#2629)
`AvatarSpec` gains `{kind: "mascot", id}`. `gems[lookKey]` gains `partsByCharacter` (character ID to slot to item
ID, or null for None; `kollab.gem` is the built-in gem). `GET/PUT /agents/appearance` carry a `revision`; a stale
PUT returns 409 `appearance_conflict`, a new reference that does not resolve returns 422 with its field (a character key is a reference even when its slot map is empty), and a
saved reference whose files are gone round-trips unchanged. A PUT's shape is checked before its revision (a `season` that is not a slug, a `gems` or look that is not an object, and malformed mascot picks are refused, never dropped, since dropping them would erase what is saved): a
malformed body returns 422 even when its revision is also stale, since a rebase cannot repair it. A stored file that cannot be read refuses every PUT with 409 `appearance_unreadable` naming the file, and the editor says to fix or move it. Saves and birth recording share one lock.

### Rendering (#2630)
Three.js renders every glTF character on one shared WebGL context, separate from the gem renderer's, so a page holds at most two avatar contexts. Activities
map through `activity.ts`: exact activity, then `working` for typing, reading, searching, messaging and tasking,
then `idle`. An `offline` agent whose character has no offline animation shows its still. Loops play until the state changes; one-shots hold their last pose, and entering one plays it from the start (straight from a loop of the same clip, it finishes that cycle); 150 ms cross-fades in 3D. Live
custom animation in Welcome, the composer, the active session and the Appearance preview, at most four live
instances at 30 fps each; rows, chips and tiles use stills.

Gem headwear (#2632) draws in the gem renderer's hat phase, fitted like a built-in hat: `perch` sits on hair or fur,
`press` flattens the coat under it. An installed hat replaces the picked, born and seasonal hat; an offline gem goes
bare-headed. Picking a built-in hat, Born or Auto clears the installed one.

## Configuration
The library folder is the only setting: it is `mascots/` inside the engine's config directory (`~/.kollab`). Caps
are fixed in code because they are the safety boundary.

## Packaging
Core. The catalog ships in `kollabor_engine`, the renderer in the web UI, and the reference examples in
`bundles/mascots/` inside the wheel and the single-file binary.

## Security and privacy
Packages are data. They cannot carry JavaScript, HTML, SVG, WASM, shaders or external URLs, and the loader only
reads blobs made from validated bytes. Assets are private to the engine and its authenticated clients; nothing
leaves the computer. Connecting to another engine uses that engine's library; IDs never authorize cross-engine
reads.

## Scenarios
- If a person installs Clay Walker and opens Appearance, then it is listed under Installed without a restart.
- If they pick Clay Walker and then the gem again, then the gem's own hat choices come back unchanged.
- If a saved character is deleted from the library, then the agent shows its roster look and Appearance names
  the missing item; reinstalling the same ID restores it without saving again.
- If two windows save, then the second saves only the fields it changed on top of what the first saved; if both
  changed the same field, the later save wins.
- If reduced motion is on, or the view is not the active one (a sidebar row), then a character holds still on one
  drawn frame that wears its parts; if WebGL is unavailable, it shows its poster at the same size.

## Failure modes
1. Unreadable or invalid manifest: listed in `errors` by basename; the other items still load.
2. Missing asset for a valid manifest: that item is rejected with `missing_asset`.
3. Catalog refreshed while a model downloads: the old request returns 404, the client refreshes once and retries,
   then shows the still.
4. WebGL context lost: visible instances rebuild from the current selection and activity on restore.
5. Avatar switched while a model loads: the late result is discarded and never replaces the new pick or writes a
   stale headshot.
6. Library folder is a symlink or unreadable: one `unsafe_path` or `unreadable_directory` error and an empty list.

## Decisions
- Packages are validated data with host-owned playback; no user renderer code. (Issue #1674 design.)
- The catalog is global per engine; per-agent picks follow the existing look keys. (Issue #1674 design.)
- The picker lives inside the existing Appearance editor, not a separate screen, and has no Refresh button:
  the catalog reloads on startup, when Appearance opens and after an install. (Mascot engine project manager,
  2026-12-11, delegated by the maintainer; prototype screens above.)
- The per-variant gem module split and gem face, eyewear and coat parts moved to #2633. Main reorganized the
  gem modules after #1674 was written, and the two reference workflows need only gem headwear and character
  parts. (Mascot engine project manager, 2026-12-11.)

## Build plan
| Issue | Owns | Waits on |
|---|---|---|
| #2628 catalog and asset routes | `kollabor_engine/mascots/`, the two routes, `bundles/mascots/`, this spec | nothing |
| #2629 appearance persistence | `gem_appearance.py`, the appearance routes, `routes/rosters.py`, `plugins/hub/rosters.py` | #2628 |
| #2630 renderer host | `frontend/src/components/mascots/` | #2628 response shape |
| #2631 picker and avatar consumers | `Avatar.tsx`, `api.ts`, `GemStudio.tsx`, catalog client | #2629, #2630 |
| #2632 gem headwear | the gem renderer's hat phase, Hat tab Installed group | #2631 |
| #2634, #2635 (#2144) | Apps mascot kind, `bundles/skills/mascot-creation/` | #2631 |

## Test plan
- Engine: `packages/kollabor-engine/tests/test_issue_2628_mascot_catalog.py` (schema, IDs, limits, symlinks,
  stale revisions, concurrent replacement, auth, the reference examples) and the #2629 appearance tests.
- Web UI: renderer unit tests and fixture pages for Clay Walker and Puddle (#2630); picker tests and screenshots
  at 1280, 820 and 390 px (#2631, #2632).
- Installed-app proof: a fresh config, the examples installed, Hamburger Hat saved on a gem and Clay Walker with
  its Flat Cap saved on another agent, checked after an engine restart and from a second browser. Recorded on
  #1674.

## Measuring success
24 visible avatars with four live custom ones keep one avatar WebGL context and at most 8 ms p95 of avatar render
and composition work per frame on the reference Mac, measured in the browser fixture.

## Docs, site and changelog
- This spec; the user guide page "Make Your Own Mascot" and the Apps docs (#2635).
- `changes/<issue>.added.md` in the first PR a user can see (#2631).
- kollabor.ai: a product shot with an installed character once #2631 lands.

## Open questions
None.
