import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("the update notice browser suite has a workflow inventory entry", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const workflow = inventory.workflows.find((item) => item.suites?.includes("issue-944-update-check"));

  assert.ok(workflow, "the update notice browser workflow must name its CI suite");
  assert.ok(
    workflow.coverage.includes("tests/issue-944-update-check-browser-acceptance.mjs"),
    "the workflow inventory must link the update notice browser proof",
  );
});
