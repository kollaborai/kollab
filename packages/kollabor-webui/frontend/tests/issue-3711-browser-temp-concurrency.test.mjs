import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { access, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import test from "node:test";

function runCleanupTests(preload) {
  const env = { ...process.env };
  delete env.NODE_TEST_CONTEXT;
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, ["--import", pathToFileURL(preload).href, "--test", "tests/issue-2008-browser-temp-cleanup.test.mjs"], {
      stdio: ["ignore", "pipe", "pipe"],
      env,
    });
    let output = "";
    child.stdout.on("data", (chunk) => { output += chunk; });
    child.stderr.on("data", (chunk) => { output += chunk; });
    child.on("error", reject);
    child.on("close", (code) => resolve({ code, output }));
  });
}

test("parallel cleanup test processes ignore other runs' worker homes", async () => {
  const root = await mkdtemp(path.join(os.tmpdir(), "issue-3711-test-"));
  const tempRoot = process.platform === "linux" ? "/tmp" : os.tmpdir();
  const foreignHomes = ["kb-issue-2008-foreign-", "kb-issue-2008-artifact-write-foreign-"]
    .map((prefix) => path.join(tempRoot, `${prefix}${process.pid}`));
  const preload = path.join(root, "foreign-homes.mjs");
  await writeFile(preload, `
    import fs from "node:fs";
    import path from "node:path";
    import { syncBuiltinESMExports } from "node:module";
    const original = fs.promises.writeFile;
    fs.promises.writeFile = async (file, ...args) => {
      if (path.basename(String(file)) === "stub.mjs") await fs.promises.mkdir(${JSON.stringify(foreignHomes[0])}, { recursive: true });
      if (path.basename(String(file)) === "remove-artifacts.mjs") await fs.promises.mkdir(${JSON.stringify(foreignHomes[1])}, { recursive: true });
      return original(file, ...args);
    };
    syncBuiltinESMExports();
  `);
  try {
    for (let attempt = 0; attempt < 5; attempt++) {
      const results = await Promise.all([runCleanupTests(preload), runCleanupTests(preload)]);
      for (const result of results) assert.equal(result.code, 0, result.output);
      await Promise.all(foreignHomes.map((home) => access(home)));
      await Promise.all(foreignHomes.map((home) => rm(home, { recursive: true, force: true })));
    }
  } finally {
    await Promise.all(foreignHomes.map((home) => rm(home, { recursive: true, force: true })));
    await rm(root, { recursive: true, force: true });
  }
});
