# Web UI browser coverage

Issue #910 tracks a browser-level inventory and verification of the Web UI.
A static source inventory is a list of candidates, not evidence that controls
are reachable, usable, or tested. A passing browser suite proves only the paths
and mocked or live boundaries it actually exercises.
The workflow inventory also records every candidate emitted by the TSX scanner
as an explicit manual gap until maintainers verify it and map it to a workflow.
The inventory test compares candidate keys with the scanner output. Keys count
each tag within its named component (or the file for candidates outside named
components), so edits to different components do not share a counter. Adding,
removing or renaming a static control requires reviewing that audit; moving one
within its component leaves the keys unchanged. This does not discover controls
created only at runtime.
After changing a `.tsx` file, run `npm run inventory:workflow` from
`packages/kollabor-webui/frontend` to rewrite the candidate list, and review its
diff as that audit.

## Running the current browser suites

CI and the store browser proof retry Chromium installation up to three times,
with a three-minute limit per attempt, and report a download/install error if
all attempts fail. The limit includes the system dependencies installed by Playwright.

From `packages/kollabor-webui/frontend`:

```sh
npm ci
npx playwright-core install chromium
npm run build
npm run test:e2e:runner
npm run inventory:controls -- /tmp/kollab-control-candidates.json
npm run test:e2e:parallel
```

The runner executes all registered independent browser suites; locally it defaults to
two workers, and CI fans the suites out across four parallel webui lane jobs
(core, learn, topics, notices) selected with `KOLLAB_BROWSER_SUITES` (#1022). Each has its own scratch home, temporary directory, browser context,
and dynamically allocated local listener. It does not inherit unrelated
environment variables. Each suite home is removed after it finishes; set
`KOLLAB_BROWSER_KEEP_TEMP=1` to retain those homes while debugging.
`KOLLAB_BROWSER_WORKERS` accepts 1–4
(CI sets it to 4); `KOLLAB_BROWSER_TIMEOUT_MS` bounds each suite (900 seconds
by default).
`CHROME_PATH` may select an existing Chromium executable. Results, captured
worker output, and suite screenshots go under a unique temporary directory or
under `KOLLAB_BROWSER_RESULTS_DIR` when specified. A failed or timed-out suite makes
the command fail. A timeout stops dispatch, requests graceful shutdown of all
active workers, and marks queued suites as `skipped`. On POSIX, the runner
checks that each owned process group has exited before reporting cleanup
complete. If a group remains after the grace period, results record
`unresolved-cleanup`, its PID/process-group ID, and the runner exits nonzero so
CI can upload the evidence. It does not force termination; that process tree
may still be running after the runner exits, so this is a visible fail-closed
limitation rather than an orphan-free guarantee. On Windows, the runner cannot
gracefully signal and verify a whole process tree with its current Node-only
mechanism. It reports cleanup as unverified and does not count that suite as
passed.

The `scrollbar-chrome` suite launches headed Chromium on Linux to measure
classic scrollbars. The CI core lane installs `xvfb` and `xauth` and runs the
suite under `xvfb-run`. The runner forwards `DISPLAY` and `XAUTHORITY` only to
suites marked `requiresXvfb`, and only when CI opts in with
`KOLLAB_BROWSER_XVFB=1`. Keep that opt-in on the `xvfb-run` invocation; do not
point it at a desktop X session. For local interactive checks, run the single
`npm run test:e2e:scrollbar-chrome` script directly.

The global stylesheet owns the scrollbar hiding policy, including the known
Radix, Monaco (normal/diff and minimap) and xterm custom chrome. The fixture
mounts production `EditorPane` and `TerminalViewer` components. After checking
hidden chrome and retained scrolling, it removes only the stylesheet's
scrollbar rules and requires those same implementations to render visible
chrome. This positive control also requires measurable classic native
scrollbars on an overflowing document and both native container axes; missing
elements cannot substitute for coverage. Browser readiness probes await their
conditions, including asynchronous results. The fixture's dialog is nonmodal so
its body scroll lock cannot mask the document scrollbar. The suite captures no
screenshots and does not exercise a live engine, touch input or assistive technology.

The sidebar footer proof opens the mocked shell at 390px and 820px, checks all
eight controls are at least 44x44 CSS pixels, and checks that the footer and
page fit without horizontal overflow. At 1280px it checks that all eight
controls stay inside the desktop row without horizontal overflow at the default
sidebar width and at the minimum saved sidebar width. It saves
`sidebar-footer-touch-targets-390.png` and
`sidebar-footer-touch-targets-820.png` and
`sidebar-footer-touch-targets-1280.png` and
`sidebar-footer-touch-targets-1280-sidebar-220.png`. Run it from the frontend directory with
`node tests/sidebar-footer-touch-target-browser-acceptance.mjs <artifact-dir>`.

The chat thread scroll proof opens a synthetic conversation at 390px and 820px
with touch enabled. It checks that the sidebar toggle, Session Controls, code
block Copy, message Copy, More and Scroll to Bottom measure at least 44x44 CSS
pixels and that neither layout overflows horizontally. The source regression
tests also cover New Session, permission decisions and the response timing
chip. The browser proof saves
`thread-scroll-to-bottom-phone-dark.png` and
`thread-scroll-to-bottom-tablet-dark.png`; run it from the frontend directory
with `node tests/thread-scroll-to-bottom-browser-acceptance.mjs`.

CI prepares the artifact directory before build and test commands and uploads
it with `if: always()`. A parallel run must not connect to a real user's
engine, use their home directory, or reuse a fixed port. The included suites
intercept application API requests or use synthetic fixtures; they do not
test a real remote agent or provider.

## Recording the chat frame by frame

The suites above play fixtures. `scripts/chat-recorder.mjs` drives the real
page against a running engine and a real agent, and records what the chat
shows on every animation frame. Use it before calling a change to the chat's
history sync, live turn or runtime done. The recorder requires the single-stream
engine routes `GET /sessions/{id}/stream` and `POST /sessions/{id}/inputs` from
the stream/API lanes. Run it against a combined stack that serves those routes;
compare a pull request's build with a baseline only when both stacks have them.
It is not part of CI: each flow is a real model turn.

From `packages/kollabor-webui/frontend`, with a web UI and engine running and
a throwaway agent in a scratch folder (Trust All, so it can run `sleep`):

```sh
npm run record:chat -- all --agent <name> --web http://127.0.0.1:8080 --engine http://127.0.0.1:7433
npm run record:chat -- cut --agent <name> --out ../../../../chat-recordings
```

A change that touches the engine needs a side engine and web UI started from
that change's checkout on ports of their own: `python -m kollabor_engine serve
--port <n>` with `KOLLAB_CONFIG_DIR` naming a folder for its token, and the web
UI with `KOLLAB_ENGINE_URL`, `KOLLAB_WEBUI_PORT` and `KOLLAB_FRONTEND_DIST`
naming the built bundle. Pass them with `--engine`, `--web` and `--token-file`.
Give the side engine, web UI, and every scratch agent the same short private
`KOLLAB_HUB_SOCKET_ROOT` (for example `/tmp/kollab-proof-123/hs`) and a
scratch `HOME` and `KOLLAB_PROJECT_ROOT`. The private socket root prevents
discovery from listing agents in the shared hub; the scratch HOME also isolates
older presence records. Run the recorder itself with the real `HOME`, since
Playwright finds its browser there; only the stack runs under a scratch `HOME`.

Each fresh browser context marks the setup guide and what's-new as seen, so a
first-run dialog cannot cover the sidebar. Each flow sends its own marked
messages, so a bubble or reply shown twice is counted exactly:

| Flow | What the page does |
|---|---|
| `plain` | One send and its reply |
| `tools` | One turn with three tool calls |
| `busy` | Sends again while its own turn runs |
| `cut`, `cuterr` | Its request's stream ends early (closed, or failed), then it sends again |
| `cutwatch` | Its request's stream ends early and it only watches from then on |
| `other` | Another client sends while its turn runs |
| `watch` | Only watches a turn another client started |
| `watchsend` | Sends while it watches another client's turn |
| `read` | Scrolls up while its own turn runs and ends |
| `three` | Three sends, each after the last settles |
| `reload` | Reloads in the middle of its own turn |
| `prompt-other` | Opens a permission prompt in the page, then approves it through a separate engine client |
| `prompt-stop` | Opens a permission prompt, then the page's own Stop ends the turn; the engine parks the prompt (it stays open by design) and the prompt row must show that parked update without a remount |
| `prompt-turn-ended` | Opens a permission prompt, then another client ends the turn; the engine parks the prompt (it stays open by design) and the prompt row must show that parked update without a remount |
| `prompt-stale-stop` | Answers a first prompt, opens a second, then sends a Stop carrying the first prompt's owner; the second prompt must stay open |
| `compact` | Seeds enough short turns, compacts the conversation, then sends again |
| `goal-reload` | **NOT RUNNABLE** with the fake model (reported, not run; reason in `NOT_RUNNABLE_FLOWS` in `scripts/chat-recorder.mjs`). It reloads while a native `/goal` runs and needs `GET /sessions/{id}/goal`, `turn.state.origin` and the `data-chat-*` tool-card attributes; ACP reports unsupported because persisted goals are unavailable. Blocked: the fake model cannot complete a goal, so the goal auto-continues and the cleanup `/goal clear` never runs, and the page gets no initial stream snapshot after reload |
| `hub-note` | Sends a hub note to the selected agent while the page's turn is running |

Run one flow or `all` against a runtime matrix by naming one sidebar identity
for each runtime:

```sh
npm run record:chat -- all --runtime-matrix "native=native-recorder,codex-cli=codex-recorder,claude-code=claude-recorder" --web http://127.0.0.1:8080 --engine http://127.0.0.1:7433 --token-file /path/to/engine.token
```

Matrix runs resolve each identity to one engine session, check the session's
configured runtime, and execute runtimes in native, codex-cli, claude-code
order. The console prints one result for each
runtime and flow. Recordings go under `--out/<runtime>/<flow>-<label>`; each
`summary.json` includes the runtime and agent identity as well as every defect
counter. `--agent <identity>` keeps the single-agent mode. Matrix agents need
their own active sessions; `hub-note` also needs each selected agent to be
reachable through the local Hub.
Because ACP does not expose persisted goals, `all --runtime-matrix` reports
`goal-reload` as unsupported for both `codex-cli` and `claude-code`.

Per flow it writes, under `--out` (default `./chat-recordings`):

- `timeline.txt`: one clock for what the page did (`##`), what the wire carried
  (each request, state update, session event and history page), what the frames
  showed (`--`, with the last rows' words) and every defect (`!!`).
- `summary.json`: the defect counts. `video.webm` and `final.png`: the screen.
  `frames.json`: every sampled frame.

Defects: `BLANK` (rows went to none), `REMOUNT-ALL` (the whole thread was
rebuilt), `MASS-FADE` (three or more rows fading in at once), `DUP-USER`,
`DUP-REPLY` and `DUP-TOOLS` (a message, a reply or a turn's tool calls shown
twice), `REPLY-GONE` (a reply left the screen), `PICKER` (an "N / M" switcher),
`ANCHOR-MOVED` and `ANCHOR-LOST` (the row a reader scrolled to moved or was
rebuilt), and `ERROR-BOX` (an error box still showing at the end). An error box
that shows and goes is logged, not counted: the cut flows drop a stream on
purpose. Each counter is reported for each flow and runtime; the command exits
1 when any recorded run shows a defect.

## Current evidence and gaps

The machine-checked workflow map is
[`tests/webui-workflow-inventory.json`](../../packages/kollabor-webui/frontend/tests/webui-workflow-inventory.json).
It names routes and controls, meaningful actions and states, registered browser
suites, and explicit limitations. Its test fails when a registered suite is
missing from the map or an entry refers to an unknown suite. CI assigns all 20
registered parallel suites to one of its four web UI lanes. The inventory is a
maintained map of known workflows, not a claim that every conditional runtime
control has been discovered.

Coverage includes Learn routes and topic flows, provider profile row and copy
flows, plugin controls, gallery viewing, editor and terminal scrolling, agent
sidebar, the responsive shell sidebar toggle touch target, and footer controls,
team launch, setup, slash command catalog, What’s
New, and chat send/receive, session switching, returning to a conversation,
browser-profile recreation, synthetic history errors, pending input and turn
settlement. The chat lifecycle proof uses synthetic services and confirms
history behavior through navigation and a recreated browser profile. Separate
component or issue-specific browser proofs cover additional chat history errors,
composer layout and session-delete errors; these are not substitutions for a
live remote persistence check. Recovered chat rows expose full-row loading, page
loading, retry and single-part expansion controls; component tests cover paging and
expansion, while the inventory marks their browser coverage as partial.

Explicit gaps remain for complete settings and permission-denied workflows,
Hub membership and trust actions, Apps/Prompts/Gem Studio end-to-end persistence,
chat attachment selection and upload states, recovered chat row paging and retry
controls, voice and PhoneLink device behavior, real remote services, physical
devices, and third-party account authentication. The deterministic suites do not
use a real provider, mutate real data or contact remote services. Add live
coverage only for a named isolated target and with authorization.

`inventory:controls` parses TSX source and emits static candidates with
`coverage: "unverified"`, including every custom component reference. This
intentionally includes non-interactive components so custom action primitives
cannot disappear from the audit based on their names. Conditional rendering and
runtime permission states still need runtime discovery and human classification.
Do not automatically click candidates against an existing installation: actions
may send messages, alter settings or remove data.
