# README screenshots

Run from the Kollab checkout with its Python environment active:

```sh
python scripts/readme_shots/run.py --out <directory> [--work <empty-directory>] [--keep]
```

The command builds the frontend into an isolated work directory, starts the local scripted model, engine, WebUI, and four demo agents, plays the checkout-fix story, captures the five views, converts them to WebP when a supported converter is available, scans the page text and output bytes for private strings, and tears down processes tied to the scratch HOME. `--work` must be empty. The default scratch directory is created under `~/.rv`; `--keep` retains it for diagnosis. No login or network model service is used. A child-only startup shim redirects OS-home and shared Hub socket-root lookups into scratch because those machine-wide discovery paths bypass `HOME`.

`README_SHOTS_CHROMIUM_ARGS` replaces the default Chromium arguments. On macOS the default enables Metal-backed WebGL for agent gems. `README_SHOTS_DENY` adds a regular expression to the runtime-derived privacy gate. The gate also rejects user/home paths, private IPv4 ranges, the current login name, and the current host name.

Output files:

- `hero-dark.webp`: coordinator conversation after the scripted fix and review.
- `shot-acp-dark.webp`: the Claude Code CLI conversation with ACP tool cards.
- `shot-apps-dark.webp`: the Apps panel.
- `shot-mobile-dark.webp`: the narrow mobile view at 1170 by 2532 pixels.
- `shot-roster-dark.webp`: the agent roster/sidebar view.
- `png/`: full-resolution PNG capture sources.
- `manifest.json`: output filenames, pixel dimensions, byte sizes, Kollab version, and source commit.

If Pillow is unavailable, the runner uses `cwebp` when installed; with neither converter it retains PNG deliverables and records those filenames in the manifest. Scratch config disables update checks to keep update notices out of the captures. The roster shot is a narrow sidebar crop. The scripted ACP harnesses are stand-ins: their tool cards and the checkout edit are real local runtime events, while their reasoning text is deterministic demo content. Reduced-motion emulation is enabled for gem blink handling because the UI does not expose a stable blink-state hook.
