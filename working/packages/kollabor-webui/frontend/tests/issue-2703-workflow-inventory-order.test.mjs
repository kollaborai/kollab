import assert from "node:assert/strict";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { regenWorkflowInventory } from "../scripts/regen-workflow-inventory.mjs";

test("workflow control inventory ignores source order and records real control changes", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "kollab-inventory-order-2703-"));
  try {
    await mkdir(path.join(root, "src"), { recursive: true });
    await mkdir(path.join(root, "tests"), { recursive: true });
    const source = path.join(root, "src/Controls.tsx");
    const inventoryFile = path.join(root, "tests/inventory.json");
    await writeFile(source, "<>\n<button>Run</button>\n<a href=\"/\">Home</a>\n</>\n");
    await writeFile(inventoryFile, JSON.stringify({ staticControlCandidates: { candidates: [] } }));

    await regenWorkflowInventory({ root, file: inventoryFile });
    const before = JSON.parse(await readFile(inventoryFile, "utf8")).staticControlCandidates.candidates;
    await writeFile(source, "<>\n<a href=\"/\">Home</a>\n<button>Run</button>\n</>\n");
    await regenWorkflowInventory({ root, file: inventoryFile });
    const reordered = JSON.parse(await readFile(inventoryFile, "utf8")).staticControlCandidates.candidates;
    assert.deepEqual(reordered, before);

    await writeFile(source, "<>\n<a href=\"/\">Home</a>\n<button>Run</button>\n<input />\n</>\n");
    await regenWorkflowInventory({ root, file: inventoryFile });
    const added = JSON.parse(await readFile(inventoryFile, "utf8")).staticControlCandidates.candidates;
    assert.equal(added.length, before.length + 1);
    assert.ok(added.includes("src/Controls.tsx:input:1"));

    await writeFile(source, "<>\n<a href=\"/\">Home</a>\n<summary>Run</summary>\n</>\n");
    await regenWorkflowInventory({ root, file: inventoryFile });
    const renamed = JSON.parse(await readFile(inventoryFile, "utf8")).staticControlCandidates.candidates;
    assert.deepEqual(renamed, ["src/Controls.tsx:a:1", "src/Controls.tsx:summary:1"]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
