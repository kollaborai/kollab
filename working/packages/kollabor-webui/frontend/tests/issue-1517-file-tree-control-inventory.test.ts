import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { controlCandidateKeys, inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("the large-workspace file tree is represented in the static control inventory", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const audited = inventory.staticControlCandidates.candidates.filter((candidate) =>
    candidate.startsWith("src/components/code/file-tree"),
  );
  const candidates = (await inventoryControls(frontendRoot)).candidates;
  const discovered = controlCandidateKeys(candidates)
    .filter((_, index) => candidates[index].file.startsWith("src/components/code/file-tree"))
    .sort();

  assert.deepEqual(audited, discovered, "file-tree inventory candidates match the current source");
});
