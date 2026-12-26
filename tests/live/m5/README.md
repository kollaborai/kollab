# m5: live proof of the shared ChatGPT login (#3085)

Proves "The shared login" in `docs/specs/agent-network-simple-flow.md` (section 9) on installed packages. One
command on a Docker host, about 45 minutes:

    python3 tests/live/m5/proof.py

Five containers on their own Docker network: the relay (`kollab relay serve`), three machines (`mac`, `server`,
`third`), each with its own HOME and address, and `fake_openai.py`, which answers for `auth.openai.com` and
`chatgpt.com` behind a throwaway CA. Its refresh tokens work once, as OpenAI's do, and it logs which address asked.
The machines sign in with the real `kollab --login openai` and run real turns against it. No real login is used or
spent, and nothing reaches the internet.

`KOLLAB_LOGIN_LIFETIME_SECONDS=600` makes a token count as expiring 600 seconds after its `iat`, and new tokens are
300 seconds old, so the refresh window opens 240 seconds after a token is made and lasts 60.

| Rows | Prove |
|---|---|
| `share at accept`, `server holds the same login, 0600`, `server runs a ChatGPT turn` | `s` on a join request; the server never signs in |
| `accept alone shares nothing`, `another account keeps its login`, `/connect share` | who gets the login |
| `one refresh, by the mac`, `everyone follows within 60 s` | one refresh per window |
| `one other machine refreshes once`, `the mac comes back and only follows` | the fallback |
| `no refresh while it is down`, `exactly one after it returns` | the directory is stopped through the window |
| `no refresh, and the one line`, `one refresh once they are back` | back with an expired login and nobody answering |
| `one refresh request` | two programs on one machine at the same moment |
| `revoke says who still holds it`, `the new login reaches the server`, `two windows, two refreshes, nobody signed out`, `the lost machine never gets it` | a lost machine |
| `logout keeps the next login out`, `a login there takes part again`, `leave drops the copy`, `the mac keeps the login` | logout and leave |
| `no token or code anywhere` | every token handed out and every join code, searched for in all files, logs, conversations and panes of every machine and the relay |

Exit 0 only when every row passes. `--keep` leaves the containers up (each stops by itself after four hours), `--no-build` uses the last image. The last line
names the evidence folder. It holds the machines' files; delete it when you are done.

## Not covered

- OpenAI itself. Whether reusing a spent refresh token also ends the newer pair needs one separate real login.
- A machine reached only through the mesh (`tests/live/m3`).
- The Connect screens (`tests/tmux/specs/shared-login-3085.json` and the unit tests).
