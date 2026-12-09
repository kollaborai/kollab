import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("custom member-expression action primitives have inventory candidates and workflow coverage", async () => {
  const candidates = await inventoryControls(frontendRoot);
  const actionTags = [
    "ActionBarPrimitive.Copy",
    "ActionBarPrimitive.ExportMarkdown",
    "ActionBarMorePrimitive.Item",
  ];

  for (const tag of actionTags) {
    assert.ok(
      candidates.candidates.some(({ file, tag: candidateTag }) => (
        file === "src/components/assistant-ui/thread.tsx" && candidateTag === tag
      )),
      `reachable ${tag} must be discovered as a static control candidate`,
    );
  }

  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const workflow = inventory.workflows.find((item) => item.name === "Assistant message actions");
  assert.ok(workflow, "assistant message actions need a workflow inventory entry");
  for (const control of ["Copy response", "More actions", "Export as Markdown"]) {
    assert.ok(workflow.controls.includes(control), `${control} needs an inventory status`);
  }
  assert.equal(workflow.status, "manual");
  assert.ok(workflow.coverage.length > 0 && workflow.limitation);
});
