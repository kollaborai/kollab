# README screenshots

Run from the Kollab checkout with its Python environment active:

```sh
python scripts/readme_shots/run.py --out <directory> [--work <empty-directory>] [--keep]
```

The command builds the frontend into an isolated work directory, starts the local scripted model, engine, WebUI, and four demo agents, plays the checkout-fix story, captures eight views and records the session as MP4, WebM and a WebP poster, converts the stills to WebP when a supported converter is available, scans the page text and output bytes for private strings, and tears down processes tied to the scratch HOME. It submits the story in the coordinator chat composer and automatically cuts detected transient raw tool-markup intervals from the recorded video. The story and captures select demo agents by their accessible names in sidebar rows; the desktop capture shows the expanded session controls and workspace views. `--work` must be empty. The default scratch directory is created under `~/.rv`; `--keep` retains it for diagnosis. No login or network model service is used. A child-only startup shim redirects OS-home and shared Hub socket-root lookups into scratch because those machine-wide discovery paths bypass `HOME`.

`README_SHOTS_CHROMIUM_ARGS` replaces the default Chromium arguments. On macOS the default enables Metal-backed WebGL for agent gems. `README_SHOTS_DENY` adds a regular expression to the runtime-derived privacy gate. The gate also rejects user/home paths, private IPv4 ranges, the current login name, and the current host name.

Output files:

- `hero-dark.webp`: coordinator conversation after the scripted fix and review.
- `shot-acp-dark.webp`: the Claude Code CLI conversation with ACP tool cards.
- `shot-apps-dark.webp`: the Apps panel.
- `shot-mobile-dark.webp`: the narrow mobile view at 1170 by 2532 pixels.
- `shot-roster-dark.webp`: the agent roster/sidebar view.
- `shot-code-dark.webp`, `shot-git-dark.webp`, `shot-terminal-dark.webp`: workspace views with expanded session controls.
- `app-demo.mp4`, `app-demo.webm`, `app-demo-poster.webp`: the recorded scripted session and poster.
- `png/`: full-resolution PNG capture sources.
- `manifest.json`: output filenames, pixel dimensions, byte sizes, Kollab version, and source commit.

Video encoding requires FFmpeg with VP9 and H.264 encoders and Pillow for the poster. Scratch config disables update checks to keep update notices out of the captures. The roster shot is a narrow sidebar crop. The scripted ACP harnesses are stand-ins: their tool cards and the checkout edit are real local runtime events, while their reasoning text is deterministic demo content. Reduced-motion emulation is enabled for gem blink handling because the UI does not expose a stable blink-state hook.

## Known blemishes

The current WebUI renders generic ACP tool titles for these harness updates, and the expanded Edit card shows its input and plain result instead of the typed Before/After diff. The capture records the stand-in's ACP update with the typed diff, but the live card does not receive it; the capture leaves that card collapsed when the diff is unavailable. The Claude shot also retains startup acknowledgments above the tool list. Live harness names appear lowercase with the generic grey dot in the sidebar. These are product/UI behaviors and remain unmodified by this screenshot lane; the relevant rendering code is `packages/kollabor-webui/frontend/src/components/assistant-ui/tool-fallback.tsx`.
