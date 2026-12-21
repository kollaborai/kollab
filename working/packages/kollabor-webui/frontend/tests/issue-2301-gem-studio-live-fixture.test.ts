import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("Gem Studio proof has a live Sapphire for Appearance", async () => {
  const source = await readFile(new URL("./gem-studio-shots.mjs", import.meta.url), "utf8");
  const pool = source.match(/const pool = \{([\s\S]*?)\n\};/)?.[1];
  assert.ok(pool, "Gem Studio proof must define its agent pool");
  const live = pool.match(/^\s*live:\s*\[([\s\S]*?)\],?$/m)?.[1];
  assert.ok(live !== undefined, "Gem Studio proof must define its live-agent response");
  assert.match(live, /\bname:\s*"sapphire"/, "Appearance needs the selected Sapphire session to resolve to a live agent");
  assert.match(live, /\bproject:\s*"\/demo"/, "the live agent must match the session's demo workspace");
});
