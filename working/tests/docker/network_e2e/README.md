# Network end to end on a real model (Docker, #2142)

Run before publishing a release. One command on a Docker host proves the agent
network with three machines and a real model:

```sh
OPENROUTER_API_KEY=... tests/docker/network_e2e/run.sh
```

| Row | Proves |
|---|---|
| `m1-join-code` | m1 starts a network on a local relay and issues a join code |
| `both-connected` | m2 joins with that code, m1 accepts, each lists the other's agent |
| `m2-to-m1-message`, `m1-to-m2-message` | each agent runs a tool on its own machine for the other and answers with the name of a randomly named file only that container holds (a name, not file contents: agents rightly refuse to hand a file's contents to a peer that asks for them) |
| `m1-contact-route` | m1 has a contact route |
| `m1-hears-knock`, `m1-accepts-knock`, `m1-allows-agent` | m3, on its own network, knocks on that route; it rings on m1; m1 accepts and allows its agent |
| `m3-to-m1-message` | m3's message reaches m1's agent and gets the name of m1's file back |
| `no-leaks` | the key and the join code appear in no log, conversation or relay output |

Exit 0 only when every row passes. Evidence (redacted) goes to the folder the
last line prints.

- Image and helpers come from `tests/docker/kill_switch/` (same Dockerfile, TLS
  front, `proxy.py`). The relay is `kollab relay serve` in a container at
  `relay.e2e.test`; nothing touches kollabor.ai.
- `E2E_RELAY=kollabor.ai` runs the same rows against the live relay instead:
  real DNS, TLS and directory, running the last release's relay. Use it to check
  that a new client still works with what is deployed. Each run leaves three
  throwaway devices (names start `e2e-<tag>-`) in that directory.
- Model: `OPENROUTER_MODEL` (default `deepseek/deepseek-v4.1-flash-1017`). About six paid
  turns per run.
- Every machine runs `approval_mode: trust_all` in its own container HOME, so
  tool calls need no keyboard. Never point this at a real HOME.
- `E2E_KEEP=1` leaves the containers up; `docker stop e2e-relay e2e-m1 e2e-m2 e2e-m3 && docker network rm e2e-net` removes them (they run with `--rm`).
- `E2E_DNS` names the DNS server the containers use. The default is the host's systemd-resolved upstream: custom docker networks cannot reach a loopback stub resolver, so outside names (openrouter.ai) would not resolve.
- `E2E_MSG_SECS` bounds each message (default 240).
- Never run with `bash -x`: it would print the join code.
- CI: the manual `network-e2e` workflow (Actions, Run workflow) runs this on a GitHub runner. It needs the `OPENROUTER_API_KEY` secret in the `e2e-model` environment; give that environment a required reviewer so a run spends credit only after approval.
