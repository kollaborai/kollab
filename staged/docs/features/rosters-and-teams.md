# Rosters and Teams

Agent names do not have to be gems. A **roster** is a set of personas (a name, a
look, a bundle, a prompt); a **team** puts personas in a reporting chain. Both are JSON.

```bash
kollab --as brand-strategist                    # a persona from any roster
kollab --as marketing-crew/brand-strategist     # when two rosters share a name
kollab --hub org marketing          # launch a team (also: /hub org marketing "launch the beta")
```

In a chat: `/hub orgs` lists the teams.

## Make your own

Put a file in `~/.kollab/rosters/` (all your folders) or `.kollab/rosters/` (one folder):

```json
{
  "name": "studio",
  "personas": [
    {"name": "ada", "display_name": "Ada", "agent": "coder", "role": "Engineer",
     "avatar": {"kind": "emoji", "value": "A"}, "color": [90, 140, 220],
     "prompt": "You build small, tested changes and say what you verified."},
    {"name": "bo", "display_name": "Bo", "agent": "research", "role": "Reviewer"}
  ]
}
```

and a team in `~/.kollab/teams/` or `.kollab/teams/`:

```json
{"name": "duo", "roster": "studio", "lead": "ada",
 "members": [{"persona": "ada"}, {"persona": "bo", "reports_to": "ada"}]}
```

Make a folder draw its agent names from a roster with `plugins.hub.roster` in
`.kollab/config.json` (or the global config); the default is `gems`.

A file with the same `name` as a bundled one replaces it. A broken file never stops
Kollab: the bad persona or file is skipped and listed under `problems` in
`GET /rosters` and `GET /teams`.

In the web UI, New Session's **Agent** field lists the folder's roster first and every
other roster's personas after it (each with its picture and job title); picking one
fills in its **Type**. The sidebar's **Agents** button shows every roster and team with
singular or plural agent counts, and can launch a team into a folder (**Launch Team**).
Rows, the chat header and the settings
call a persona by its display name.
Long names wrap in the Agents list on narrow screens so the full label stays readable.
In a team roster, a lead's “Lead” label appears beside the name without repeating below it.

Gem birth appearance uses lowercase ASCII slug names, matching the engine's
identity contract. Appearance keys for another folder or device can include
Unicode in the location suffix (for example, `lapis@東京🪩`).

The engine and browser fallback share a versioned birth appearance contract in
`tests/fixtures/gem-birth-appearance.v1.json`. If a deliberate draw or wardrobe
change alters a birth, update both the `engine` and `browser` values for the
affected cases from their production implementations, then run
`python -m pytest packages/kollabor-engine/tests/test_issue_909_birth_appearance_contract.py`
and, from `packages/kollabor-webui/frontend`,
`npx vitest run tests/issue-909-birth-appearance.test.ts`. Keep both sides
independently checked against the fixture; do not copy one implementation's
output into both expected values. A recorded bare coat uses `hair: "none"` to
mark that its draw is final; the browser fallback omits that field, so the test
normalizes this representation before comparing the complete appearance.

Web/engine: `GET /rosters`, `GET /teams`, `POST /teams/<name>/launch {"workspace": "..."}`.
Contract and every field: [docs/specs/rosters-and-teams.md](../specs/rosters-and-teams.md).
