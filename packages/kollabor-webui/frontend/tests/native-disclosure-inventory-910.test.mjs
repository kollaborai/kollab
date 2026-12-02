import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { extractControlCandidates } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("all native summary controls have an explicit workflow inventory entry", async () => {
  const source = await readFile(path.join(frontendRoot, "src/App.tsx"), "utf8");
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const candidates = extractControlCandidates(source, "src/App.tsx");
  assert.ok(candidates.some((candidate) => candidate.tag === "summary" && candidate.textHint === "Harness Plan"));

  const workflow = inventory.workflows.find((item) => item.name === "Native disclosure controls");
  assert.ok(workflow, "native summary controls need a workflow entry");
  for (const control of [
    "Harness Plan summary",
    "Recovered tool disclosure",
    "Hub message fields disclosure",
    "Full permission request details summary",
    "Learn recovery disclosure",
    "Form section disclosure",
    "Agent version details disclosure",
    "Online agents disclosure",
  ]) {
    assert.ok(workflow.controls.includes(control), `${control} needs a coverage status`);
  }
  assert.equal(workflow.status, "manual");
  assert.ok(workflow.coverage.length > 0 && workflow.limitation);
});
