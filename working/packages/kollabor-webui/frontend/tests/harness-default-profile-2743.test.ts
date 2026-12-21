import assert from "node:assert/strict";
import test from "node:test";
import { startingChoice } from "../src/components/shell/starting-choice.ts";

// A fresh install's first Profile is usually on a harness (Codex, Claude Code). Marked Default in
// Settings > Providers, it is what New Session starts on, not the built-in "default" (#2743).
const profiles = [{ name: "default" }, { name: "Codex", provider: "acp" }];
const codexTerra = {
  name: "Codex Terra",
  profile: "Codex",
  provider: "acp",
  model: "gpt-6.1-terra",
  effort: "",
};

test("a Default Profile on a harness is where New Session starts", () => {
  assert.deepEqual(startingChoice(profiles, "default", codexTerra), {
    profile: "Codex",
    provider: "acp",
    model: "gpt-6.1-terra",
    effort: "",
  });
});

test("a Default Profile on a harness that was removed is not used", () => {
  assert.deepEqual(startingChoice([{ name: "default" }], "default", codexTerra), {
    profile: "default",
    provider: "",
    model: "",
    effort: "",
  });
});
