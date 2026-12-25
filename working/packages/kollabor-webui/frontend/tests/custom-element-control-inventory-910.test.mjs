import assert from "node:assert/strict";
import test from "node:test";
import { extractControlCandidates } from "../scripts/inventory-webui-controls.mjs";

test("discovers lowercase custom elements that can own their interaction", () => {
  const source = "<kollab-copy-action />";
  const candidates = extractControlCandidates(source, "src/custom-action.tsx");

  assert.ok(
    candidates.some(({ tag }) => tag === "kollab-copy-action"),
    "custom element actions must remain visible to the candidate audit",
  );
});
