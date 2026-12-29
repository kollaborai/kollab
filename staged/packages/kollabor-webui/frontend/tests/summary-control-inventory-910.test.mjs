import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { extractControlCandidates } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("native summary controls have an explicit workflow inventory entry", async () => {
  const source = await readFile(path.join(frontendRoot, "src/App.tsx"), "utf8");
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const candidates = extractControlCandidates(source, "src/App.tsx");

  assert.ok(candidates.some((candidate) => candidate.tag === "summary" && candidate.textHint === "Harness Plan"));
  assert.ok(inventory.workflows.some((workflow) => workflow.controls.includes("Harness Plan summary")));
});
