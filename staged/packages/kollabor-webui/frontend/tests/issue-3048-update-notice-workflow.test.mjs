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

test("the update notice browser suite is assigned to the core CI lane", async () => {
  const workflowPath = path.resolve(frontendRoot, "../../../.github/workflows/ci.yml");
  const workflow = await readFile(workflowPath, "utf8");
  const coreLane = workflow.match(/- lane: core\s*\n\s+suites:\s*([^\n]+)/)?.[1];

  assert.ok(
    coreLane?.split(",").map((name) => name.trim()).includes("issue-944-update-check"),
    "the update notice browser suite must run in the core CI lane",
  );
});

test("available update notice actions take a separate row on narrow screens", async () => {
  const app = await readFile(path.join(frontendRoot, "src/App.tsx"), "utf8");
  const updateNotice = app.match(/<NoticeBar\s+urgent=\{desktopUpdateProgress\?\.stage === "failed"\}[\s\S]*?<\/NoticeBar>/)?.[0] ?? "";
  const actionRow = updateNotice.match(/<div className="([^"]*max-sm:basis-full[^"]*)">([\s\S]*?)<\/div>/);

  assert.ok(actionRow, "available update actions should take a full row on narrow screens");
  for (const action of ["Check Again", "Release notes", "Update Now", "Remind me later"])
    assert.ok(actionRow[2].includes(action), `the narrow action row should include ${action}`);
});
