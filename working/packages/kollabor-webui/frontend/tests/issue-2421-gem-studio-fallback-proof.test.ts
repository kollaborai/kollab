import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("Gem Studio scroll proof stages a fallback gem and checks the selected Hat", async () => {
  const source = await readFile(new URL("./gem-studio-shots.mjs", import.meta.url), "utf8");
  const pool = source.match(/const pool = \{([\s\S]*?)\n\};/)?.[1];
  assert.ok(pool, "Gem Studio proof must define its agent pool");

  const agents = pool.match(/agents:\s*\[([\s\S]*?)\n\s*\],\n\s*live:/)?.[1];
  assert.ok(agents, "Gem Studio proof must define its all-gems pool");
  const fallback = agents.match(/\{\s*name:\s*"sapphire"([\s\S]*?)\}/)?.[1];
  assert.ok(fallback, "the fallback gem must be present in the proof pool");
  assert.doesNotMatch(fallback, /\bavatar\s*:/, "Sapphire must exercise the missing-avatar gem fallback");

  assert.match(
    source,
    /pool\.agents\.filter\(\(agent\) => !agent\.avatar \|\| agent\.avatar\.kind === "gem"\)\.length/,
    "the proof must count missing-avatar agents as gems",
  );
  assert.match(source, /getByText\("No Gems", \{ exact: true \}\)/, "the proof must reject an empty preview");

  const narrowScenario = source.match(/if \(width < 1024\) \{([\s\S]*?)\n    \}/)?.[1];
  assert.ok(narrowScenario, "the narrow-screen scenario must be present");
  assert.match(narrowScenario, /name: "Elf", exact: true/, "the proof must choose Elf after opening Hat");
  assert.match(narrowScenario, /await choice\.click\(\)/, "the proof must apply the Hat choice");
  assert.match(narrowScenario, /scrolled preview is not visible/, "the proof must check that the preview stays visible");
  assert.match(narrowScenario, /hat choice was not applied/, "the proof must check the selected Hat state");
  const screenshot = narrowScenario.indexOf("-scrolled.png");
  const focusedExit = narrowScenario.indexOf("if (onlyCase === `${name}/${theme}/${pointer}/${surface}`) return;");
  assert.ok(screenshot >= 0, "the proof must save the scrolled selection screenshot");
  assert.ok(focusedExit > screenshot, "the filtered scroll proof must finish after its checked screenshot");

  const sidebar = source.match(/const ensureSidebar = async \(page\) => \{([\s\S]*?)\n\};/)?.[1];
  assert.ok(sidebar, "the proof must open its settings navigation");
  assert.match(
    sidebar,
    /const state = await sidebar\.getAttribute\("data-state"\)\.catch\(\(\) => null\);[\s\S]*const open = mobile[\s\S]*: state === "expanded";/,
    "a missing desktop sidebar state must be treated as closed so the proof opens it",
  );
});
