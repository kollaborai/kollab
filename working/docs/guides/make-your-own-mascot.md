# Make Your Own Mascot

An agent can wear a hat on its gem, or be drawn as a character instead of a gem. Kollab comes with three you
can add from Apps (Clay Walker, Puddle and Hamburger Hat). This page shows how to make your own.

## Ask an agent

Kollab's own agents have the `mascot-creation` skill (an agent you made has it when its `agent.json` lists it
or uses `"*"`). Tell it what you want, for example:

- "Make a party hat for your gem."
- "Make a small green dragon character that breathes a puff of smoke when it's working."
- "Make a 3D robot with an antenna hat."

It copies a starter into `~/kollab-mascots/<name>/`, initializes a git repository when git is available, changes it,
checks it and installs it. Then pick it in Agent Settings, under Appearance: characters are in the Avatar tab and
gem hats in the Hat tab, both under Installed.

## Do it yourself

1. Copy a starter: `kollab --mascot new <starter> ~/kollab-mascots/<name>`. The folder name is at most 40 characters, starts with a letter, and uses lowercase letters, digits and dashes. Starters: `hamburger-hat` (a gem hat,
   one JSON file), `puddle` (a 2D character drawn from shapes), `clay-walker` (a 3D character and its hat, built
   with Node.js and Three.js).
2. Record the starter: `cd ~/kollab-mascots/<name> && git init -q && git add -A && git commit -qm "Start from the starter"`.
3. Edit the JSON (and for `clay-walker`, `author.mjs`, then `npm install && npm run build`). For `puddle` and
   `clay-walker`, redraw the still shown in lists to match: edit `draw-poster.py`, then run
   `python3 draw-poster.py poster.png`.
4. Install it: `kollab --mascot install ~/kollab-mascots/<name>`. If something is wrong it names the file and the
   field (`schema` means the file's shape is wrong: compare it with the starter); fix it and run the command again.

The full rules are in the [mascot spec](../specs/mascot-extension-system.md), and the skill
(`bundles/skills/mascot-creation/SKILL.md`) has a shorter version.

## Remove one

Delete its manifest from `~/.kollab/mascots/characters/` or `~/.kollab/mascots/parts/`, then its folder in
`~/.kollab/mascots/assets/`. Mascots added from Apps are removed from Apps. One you install with
`kollab --mascot install`, even one Apps added first, is yours: Apps then leaves it alone.
