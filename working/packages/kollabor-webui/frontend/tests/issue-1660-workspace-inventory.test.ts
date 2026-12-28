import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { controlCandidateKeys, inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("the remote workspace status has a static control inventory disposition", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const candidates = (await inventoryControls(frontendRoot)).candidates;
  const status = candidates.find((candidate) => (
    candidate.file === "src/components/shell/SessionPanel.tsx"
    && candidate.attributes.role === '"status"'
    && /working directory/i.test(candidate.textHint)
  ));

  assert.ok(status, "the remote workspace explanation must be discovered as a static control candidate");
  const key = controlCandidateKeys(candidates)[candidates.indexOf(status)];
  assert.ok(
    inventory.staticControlCandidates.candidates.includes(key),
    `the remote workspace explanation needs an inventory disposition: ${key}`,
  );
});
