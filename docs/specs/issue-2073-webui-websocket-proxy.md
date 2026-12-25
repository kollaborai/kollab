# LAN Web UI WebSocket proxy

Issue: #2073  
Status: Implemented  
Owner: Web UI maintainers  
Priority score: N/A: reach and ongoing upkeep were not measured in the issue | Blocks go-live: no

## Problem
When a browser opens the Web UI from another device on a configured private network, the frontend reaches the engine through `/engine`. The Web UI proxy handled HTTP only, so the hub feed and plugin WebSocket routes failed. Terminal fell back to repeated HTTP requests. Issue #2073 reports the gap; no frequency or usage measurements were recorded.

## Goal and non-goals
Let same-origin browsers on configured private networks use engine WebSocket routes through the Web UI. Carry terminal, hub and permitted plugin traffic while applying the existing private-WebUI boundary and route guards.

Keep the engine's route behavior and authentication in place. This is not a general public WebSocket relay, a new engine route, or a change to PhoneLink's encrypted tunnel. A PhoneLink terminal that cannot carry WebSockets keeps its HTTP fallback.

## Value and priority
N/A: the issue establishes a real user-facing gap, but it has no measured reach, effort estimate or upkeep estimate from which to calculate a comparable priority score.

## User experience
- A person opens the Web UI from a browser on the same allowed private network and uses Terminal, the hub feed or an allowed plugin socket as usual.
- The LAN terminal uses one native browser WebSocket instead of repeated terminal HTTP requests. No new screen, label or control is shown.
- A phone whose PhoneLink transport does not carry WebSockets keeps the existing HTTP terminal socket.
- A refused connection closes before the engine sees it. If the engine cannot be reached, the browser socket closes with an unavailable error.
- Remote budget: LAN terminal uses one WebSocket and no polling. PhoneLink screens and their existing fallback budget do not change. N/A for this proxy: no new PhoneLink screen or response payload is added.
- Accessibility: N/A; there are no new controls or labels. Existing terminal keyboard and screen-reader behavior is unchanged.

## Surfaces
- Web UI: the terminal, hub feed and allowed plugin WebSocket paths can use `/engine`; no layout change at 1280, 820 or 390 px.
- TUI: N/A; this browser proxy does not affect terminal UI rendering.
- CLI flags and pipe mode: no new flags or pipe behavior. Existing `--web-ui-hosts` configures the private interfaces used by this feature.
- Desktop app and phone wrappers: no desktop wrapper change. PhoneLink retains its current transport and HTTP fallback when its tunnel cannot carry a socket.
- Agents and the hub: the hub feed and allowed plugin WebSocket routes can pass through the proxy. Agents gain no new tool or remote-computer access.
- Engine routes and hook events: no new engine route or event. The proxy reaches existing engine WebSocket handlers.

## What people see
Terminal opens and exchanges input and output over a WebSocket from a LAN browser, with no repeated terminal requests. Hub and allowed plugin sockets work through the same Web UI origin. No new UI text is introduced.

## Contract
- The Web UI accepts `WS /engine/{path:path}` and preserves the query string when it builds the upstream engine URL.
- It applies the shared private-WebUI boundary: the request Host must be allowed, forwarded-client headers are refused, the client must be in a configured private network, and the Origin must be safe. A non-local WebSocket without an Origin is refused.
- Before opening upstream, it applies the engine route guards: remote PhoneLink management stays local-only, and remote plugin paths must pass the engine's existing plugin allow list.
- The proxy forwards allowed authorization and application headers, removes hop-by-hop and forwarded-client headers, removes client-provided `x-kollab-*` headers, and injects `x-kollab-plugin-remote: 1` for an allowed remote plugin route.
- Text and binary frames, the negotiated subprotocol, and close code and reason pass in both directions. The upstream frame limit is 16 MiB; its queue is bounded to eight messages and close timeout is two seconds.
- The upstream connection targets the configured local engine directly and ignores environment proxy settings.
- `createTerminalSocket()` chooses the browser's native WebSocket for LAN Web UI URLs. The phone app keeps its HTTP terminal path when its PhoneLink tunnel does not advertise WebSocket support.
- `websockets` is declared by the Web UI package.

## Configuration
There is no new setting. Existing `--web-ui-hosts` selects the private interfaces and networks. The WebSocket route and its frame and queue limits are fixed in code to match the engine's frame limit and bound relay resources.

## Packaging
The proxy belongs in the Web UI server package because it bridges browser requests to that app's configured engine. The Web UI package declares its `websockets` dependency.

## Security and privacy
The browser connects to the configured Web UI origin, and the Web UI connects to its local engine. The Web UI can relay the frames and authorization needed by the existing engine route. Host, client-network, forwarded-header and Origin checks run before upstream connection. Remote PhoneLink requests and plugin routes outside the existing allow list are refused. Client-supplied internal Kollab headers cannot forge the remote-plugin marker. The engine connection does not use an outside environment proxy.

## Scenarios
- If a browser has an allowed Host, is inside a configured private network and uses the allowed Web UI Origin, then an existing terminal, hub or permitted plugin socket can connect through `/engine`.
- If a non-local browser has no allowed Origin, uses an unsafe Origin, supplies forwarded-client headers or is outside the configured network, then the request is refused before upstream connection.
- If a remote client requests PhoneLink management or a plugin path not allowed for remote use, then the route guard refuses it before upstream connection.
- If a PhoneLink client cannot tunnel WebSockets, then Terminal keeps its existing HTTP socket fallback.
- If the local engine is unavailable, then the browser socket closes with an unavailable error rather than hanging.

## Failure modes
- Disallowed Host: refuse the request.
- Forwarded-client header present: refuse the request.
- Client outside configured private networks: refuse the sensitive request.
- Missing or unsafe remote Origin: refuse the WebSocket.
- Remote PhoneLink management or a disallowed plugin route: refuse before opening upstream.
- Local engine connection fails: close the browser socket with code 1011 and an unavailable message.
- Either side closes or disconnects: cancel the other relay task and close upstream; the upstream close timeout is two seconds.
- A frame exceeds the engine's 16 MiB limit: the WebSocket library rejects it.

## Decisions
- Issue #2073's implementation uses one `/engine/{path:path}` proxy so existing terminal, hub and permitted plugin WebSockets share the Web UI boundary.
- The proxy reuses the existing boundary and plugin guards so remote access follows the same private-network and route rules as HTTP.
- PhoneLink remains a separate, terminal-specific tunnel; its HTTP fallback remains available for clients without WebSocket transport support.

## Build plan
- Completed: Web UI server route, shared boundary checks and upstream relay in `packages/kollabor-webui/src/kollabor_webui/server.py`.
- Completed: LAN terminal transport selection in `packages/kollabor-webui/frontend/src/components/terminal/terminal-http-socket.ts`.
- Completed: declared dependency and proxy regression coverage in the Web UI package and `tests/unit/test_issue_2073_webui_ws_proxy.py`.

## Test plan
- `tests/unit/test_issue_2073_webui_ws_proxy.py` exercises text and binary relay, authorization and subprotocol forwarding, close propagation, invalid remote boundaries, plugin marker protection and upstream limits.
- `packages/kollabor-webui/frontend/tests/terminal-websocket-proxy-2073.test.ts` covers terminal transport selection.
- The browser proof uses a private non-loopback Web UI address, a real engine and shell, and checks that LAN terminal traffic uses one WebSocket without polling.
- Existing PhoneLink terminal socket tests cover its separate tunnel and HTTP fallback.

## Measuring success
The browser proof shows one terminal WebSocket and no repeated terminal HTTP requests from a LAN browser; the unit and frontend tests protect the route and transport choice.

## Docs, site and changelog
- Repository docs: this spec and the PhoneLink terminal spec's description of the remaining fallback.
- In the app: N/A; there are no new labels or help topics.
- kollabor.ai: N/A; this is a local Web UI networking behavior.
- Changelog: the issue's existing `changes/2073.fixed.md` entry.

## Open questions
None.
