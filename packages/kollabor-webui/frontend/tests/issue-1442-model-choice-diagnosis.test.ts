import assert from "node:assert/strict";
import test from "node:test";

import { applyModelChoice, PickError } from "../src/components/shell/model-choice.ts";

const choice = {
  profile: "openai-oauth",
  provider: "openai_responses",
  model: "gpt-6-luna",
  effort: "high",
};

function apiFor(session: Record<string, unknown>) {
  return {
    setSessionProfile: async () => ({ session_id: "s1", ...session }),
    getSession: async () => ({ session_id: "s1", ...session }),
  } as never;
}

test("a returned mismatch does not blame environment settings without evidence", async () => {
  const error = await applyModelChoice(
    apiFor({ profile: "openai-oauth", model: "claude-opus-5", effort: "medium" }),
    { session_id: "s1", profile: "claude-code" },
    choice,
  ).catch((reason) => reason);

  assert.ok(error instanceof PickError);
  assert.equal(
    error.message,
    "openai-oauth kept claude-opus-5 · medium. The provider reported a different effective model or effort.",
  );
  assert.deepEqual(
    [error.session?.profile, error.session?.model, error.session?.effort],
    ["openai-oauth", "claude-opus-5", "medium"],
  );
});

test("a returned mismatch names the environment variable that actually overrides it", async () => {
  const error = await applyModelChoice(
    apiFor({
      profile: "openai-oauth",
      model: "gpt-5.4",
      effort: "low",
      model_override_env: "KOLLAB_OPENAI_OAUTH_MODEL",
      effort_override_env: "KOLLAB_EFFORT",
    }),
    { session_id: "s1", profile: "claude-code" },
    choice,
  ).catch((reason) => reason);

  assert.ok(error instanceof PickError);
  assert.equal(
    error.message,
    "openai-oauth kept gpt-5.4 · low. KOLLAB_OPENAI_OAUTH_MODEL and KOLLAB_EFFORT override the selection.",
  );
});
