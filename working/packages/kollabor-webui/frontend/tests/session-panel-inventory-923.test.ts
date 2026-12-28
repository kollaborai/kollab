// Run: node --test tests/session-panel-inventory-923.test.ts (Node 24 strips the types).
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { controlCandidateKeys, inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("the MCP retry control has a static inventory disposition", async () => {
  const inventory = JSON.parse(
    await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"),
  );
  const { candidates } = await inventoryControls(frontendRoot);
  const retryControl = candidates.find(
    ({ file, attributes }) =>
      file === "src/components/shell/SessionPanel.tsx" &&
      attributes["aria-label"] === '"Retry MCP data"',
  );

  assert.ok(retryControl, "SessionPanel must expose the MCP retry action as a control candidate");
  const candidateId = controlCandidateKeys(candidates)[candidates.indexOf(retryControl)];
  assert.ok(
    inventory.staticControlCandidates.candidates.includes(candidateId),
    `missing static inventory disposition for ${candidateId}`,
  );
});
