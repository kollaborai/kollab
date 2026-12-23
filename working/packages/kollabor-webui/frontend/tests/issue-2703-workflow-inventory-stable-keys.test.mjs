import assert from "node:assert/strict";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { regenWorkflowInventory } from "../scripts/regen-workflow-inventory.mjs";

test("workflow control inventory keys survive source line movement", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "kollab-inventory-2703-"));
  try {
    await mkdir(path.join(root, "src"), { recursive: true });
    await mkdir(path.join(root, "tests"), { recursive: true });
    const source = path.join(root, "src/Controls.tsx");
    const inventoryFile = path.join(root, "tests/inventory.json");
    await writeFile(source, "<button>Run</button>\n");
    await writeFile(inventoryFile, JSON.stringify({ staticControlCandidates: { candidates: [] } }));

    await regenWorkflowInventory({ root, file: inventoryFile });
    const before = JSON.parse(await readFile(inventoryFile, "utf8")).staticControlCandidates.candidates;

    await writeFile(source, "// moved down without changing the control\n<button>Run</button>\n");
    await regenWorkflowInventory({ root, file: inventoryFile });
    const after = JSON.parse(await readFile(inventoryFile, "utf8")).staticControlCandidates.candidates;

    assert.deepEqual(after, before);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

