import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { controlCandidateKeys, inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("ModelPicker controls stay synchronized with the workflow inventory", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const actual = controlCandidateKeys((await inventoryControls(frontendRoot)).candidates
    .filter(({ file }) => file === "src/components/shell/ModelPicker.tsx")).sort();
  const recorded = inventory.staticControlCandidates.candidates
    .filter((candidate) => candidate.startsWith("src/components/shell/ModelPicker.tsx:"));

  assert.ok(actual.length > 0, "ModelPicker.tsx must contain static control candidates");
  assert.deepEqual(recorded, actual, "ModelPicker control locations must be recorded in the workflow inventory");
});
