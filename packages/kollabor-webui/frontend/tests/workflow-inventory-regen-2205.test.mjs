import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { spawnSync } from "node:child_process";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const inventoryFile = path.join(root, "tests/webui-workflow-inventory.json");

test("inventory:workflow rewrites stale candidates and keeps the rest of the audit (#2205)", async () => {
  const dir = await mkdtemp(path.join(tmpdir(), "kollab-inventory-2205-"));
  try {
    await mkdir(path.join(dir, "scripts"), { recursive: true });
    await mkdir(path.join(dir, "src"), { recursive: true });
    await mkdir(path.join(dir, "tests"), { recursive: true });
    await cp(path.join(root, "scripts/inventory-webui-controls.mjs"), path.join(dir, "scripts/inventory-webui-controls.mjs"));
    await cp(path.join(root, "scripts/regen-workflow-inventory.mjs"), path.join(dir, "scripts/regen-workflow-inventory.mjs"));
    await cp(path.join(root, "package.json"), path.join(dir, "package.json"));
    await cp(path.join(root, "tests/webui-workflow-inventory.test.mjs"), path.join(dir, "tests/webui-workflow-inventory.test.mjs"));
    await symlink(path.join(root, "node_modules"), path.join(dir, "node_modules"), "dir");
    await writeFile(path.join(dir, "src/Controls.tsx"), "<button>Ready</button>\n");

    const original = JSON.parse(await readFile(inventoryFile, "utf8"));
    const stale = structuredClone(original);
    stale.staticControlCandidates.candidates = ["src/Gone.tsx:1:1:button"];
    const file = path.join(dir, "tests/webui-workflow-inventory.json");
    await writeFile(file, `${JSON.stringify(stale, null, 2)}\n`);

    const command = spawnSync("npm", ["run", "inventory:workflow"], { cwd: dir, encoding: "utf8" });
    assert.equal(command.status, 0, `${command.stdout}\n${command.stderr}`);

    const written = JSON.parse(await readFile(file, "utf8"));
    const discovered = (await inventoryControls(dir)).candidates.map(
      ({ file: source, line, column, tag }) => `${source}:${line}:${column}:${tag}`,
    );
    assert.deepEqual(written.staticControlCandidates.candidates, discovered);
    assert.deepEqual(
      { ...written, staticControlCandidates: { ...written.staticControlCandidates, candidates: [] } },
      { ...original, staticControlCandidates: { ...original.staticControlCandidates, candidates: [] } },
    );
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("the inventory failure names the command and package.json defines it (#2205)", async () => {
  const pkg = JSON.parse(await readFile(path.join(root, "package.json"), "utf8"));
  assert.equal(pkg.scripts["inventory:workflow"], "node scripts/regen-workflow-inventory.mjs");
  const check = await readFile(path.join(root, "tests/webui-workflow-inventory.test.mjs"), "utf8");
  assert.match(check, /npm run inventory:workflow/);
});
