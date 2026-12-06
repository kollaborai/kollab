# Mascot reference examples

These files are original, copyable data packages for the mascot extension contract.

- `hamburger-hat/local.hamburger-hat.json` is a one-file gem crown overlay.
- `clay-walker/` contains Three.js authoring source, the exported character GLB, its poster, and a matching rigid headwear part. The character walks and changes face by named animation clip; the part is authored at the `Headwear` anchor.
- `puddle/` contains an animated data-only 2D character and its still poster. Its headwear anchor moves by frame.

The clay model is reproducible with Three.js `0.187.0`. From this directory, install the authoring-only dependency and run `npm run build` in `clay-walker/`. The generated poster uses the adjacent Python script and standard library only. The runtime package consumes the JSON and binary assets; it never imports `author.mjs`.

Reference package files are grouped for review. Installation copies the JSON definitions into the engine's parts/characters folders and binary assets into the character's asset directory, as described by the issue contract.

The rigid headwear manifest declares only `format` and `model`. Its selected character slot supplies the anchor name; the host attaches the GLB at `character.slots[part.slot].anchor` and inherits that node's animated transform. A skinned clothing manifest likewise declares only `format` and `model`; its selected character slot owns the target skin name. This host currently mounts rigid `mesh3d` parts only; skinned skeleton comparison and binding remain for the integration/runtime lane.

`mountMascotHost(canvas, input, loadAsset, backend?)` accepts an optional `Mascot3DBackend`. Its `render(scene, camera, output, canvas, width, height)` callback draws a frame through the caller-owned renderer/compositor. The callback owner keeps and restores the shared WebGL context and dispatches `mascot-webgl-context-restored` after restoration. The host disposes its mascot scene and assets but does not dispose an injected backend. The default backend remains for isolated examples and creates one shared renderer for this mascot host; app integration must inject the existing GemEngine backend to avoid allocating another context. The integration lane owns adapting GemEngine and proving the combined one-context path.
