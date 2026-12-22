import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { controlCandidateKeys, inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("custom dialog close and cancel primitives remain in the control inventory", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const candidates = await inventoryControls(frontendRoot);
  const controls = [
    ["src/components/apps/AppsDialog.tsx", "DialogClose", 341],
    ["src/components/shell/ProfilesDialog.tsx", "AlertDialogCancel", 618],
  ];
  const audited = new Set(inventory.staticControlCandidates.candidates);
  const candidateKeys = controlCandidateKeys(candidates.candidates);

  for (const [file, tag, line] of controls) {
    const candidate = candidates.candidates.find((item) => item.file === file && item.tag === tag && item.line === line);
    assert.ok(candidate, `reachable ${tag} at ${file}:${line} must be a static control candidate`);
    assert.ok(
      audited.has(candidateKeys[candidates.candidates.indexOf(candidate)]),
      `${tag} at ${file}:${line} must have an inventory disposition`,
    );
  }

  const apps = inventory.workflows.find((workflow) => workflow.name === "Apps, prompts and Gem Studio");
  assert.ok(apps?.controls.includes("DialogClose"), "the Apps dialog close action needs a workflow entry");
});
