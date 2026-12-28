import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("recovered chat row paging, retry and part controls have an explicit inventory entry", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const workflow = inventory.workflows.find((item) => item.name === "Recovered chat row content");
  assert.ok(workflow, "reachable recovered chat row controls have no workflow entry");
  for (const control of ["Load full row", "Load more parts", "Retry", "Expand full part"]) {
    assert.ok(workflow.controls.includes(control), `${control} is missing from the workflow inventory`);
  }
  for (const state of ["paged row not loaded", "load error and retry", "all parts loaded"]) {
    assert.ok(workflow.states.includes(state), `${state} must be inventoried`);
  }
  assert.ok(["automated", "partial", "manual"].includes(workflow.status), `${workflow.name} has an invalid status`);
  assert.ok(workflow.coverage?.length > 0, "the recovered row entry must link its tests");
  if (workflow.status !== "automated") {
    assert.ok(workflow.limitation, "the recovered row entry must name its browser gap");
  }
});
