// Rewrites staticControlCandidates.candidates in tests/webui-workflow-inventory.json from the TSX source (#2205).
// Run from packages/kollabor-webui/frontend with `npm run inventory:workflow`, then read the diff: it is the audit of
// the controls a change added, moved or removed.
import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { inventoryControls } from "./inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

export async function regenWorkflowInventory({
  root = frontendRoot,
  file = path.join(root, "tests/webui-workflow-inventory.json"),
} = {}) {
  const inventory = JSON.parse(await readFile(file, "utf8"));
  inventory.staticControlCandidates.candidates = (await inventoryControls(root)).candidates.map(
    ({ file: source, line, column, tag }) => `${source}:${line}:${column}:${tag}`,
  );
  await writeFile(file, `${JSON.stringify(inventory, null, 2)}\n`);
  return inventory.staticControlCandidates.candidates.length;
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const count = await regenWorkflowInventory();
  console.log(`Wrote ${count} control candidates to tests/webui-workflow-inventory.json; review the diff.`);
}
