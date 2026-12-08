import assert from "node:assert/strict";
import { mkdtemp, readdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { runBrowserSuites } from "../scripts/browser-acceptance-runner.mjs";

async function runStubSuite(exitCode) {
  const tempRoot = process.platform === "linux" ? "/tmp" : os.tmpdir();
  const root = await mkdtemp(path.join(tempRoot, "issue-2008-runner-test-"));
  const script = path.join(root, "stub.mjs");
  const homePrefix = "kb-issue-2008-";
  const before = new Set(await readdir(tempRoot));
  await writeFile(script, `process.exit(${exitCode});\n`);
  try {
    const [result] = await runBrowserSuites({
      suites: [{ name: "issue-2008", script }],
      workers: 1,
      timeoutMs: 3000,
      root,
      artifacts: root,
    });
    const createdHomes = (await readdir(tempRoot))
      .filter((name) => name.startsWith(homePrefix) && !before.has(name));
    assert.equal(createdHomes.length, 0, "runner-created worker homes must be removed");
    assert.equal(result.ok, exitCode === 0);
    assert.equal(await readdir(result.artifacts).then((files) => files.includes("output.log")), true,
      "suite output artifacts must remain available");
  } finally {
    const createdHomes = (await readdir(tempRoot))
      .filter((name) => name.startsWith(homePrefix) && !before.has(name));
    await Promise.all(createdHomes.map((name) => rm(path.join(tempRoot, name), { recursive: true, force: true })));
    await rm(root, { recursive: true, force: true });
  }
}

test("browser runner removes its temporary home after a passing suite", async () => {
  await runStubSuite(0);
});

test("browser runner removes its temporary home after a failing suite", async () => {
  await runStubSuite(1);
});

test("browser runner removes its temporary home when output artifact persistence fails", async () => {
  const tempRoot = process.platform === "linux" ? "/tmp" : os.tmpdir();
  const root = await mkdtemp(path.join(tempRoot, "issue-2008-artifact-write-test-"));
  const script = path.join(root, "remove-artifacts.mjs");
  const homePrefix = "kb-issue-2008-artifact-write-";
  const before = new Set(await readdir(tempRoot));
  await writeFile(script, `import { rm } from "node:fs/promises"; await rm(process.env.KOLLAB_BROWSER_ARTIFACT_DIR, { recursive: true, force: true });\n`);
  try {
    await assert.rejects(runBrowserSuites({
      suites: [{ name: "issue-2008-artifact-write", script }],
      workers: 1,
      timeoutMs: 3000,
      root,
      artifacts: root,
    }), { code: "ENOENT" });
    const createdHomes = (await readdir(tempRoot))
      .filter((name) => name.startsWith(homePrefix) && !before.has(name));
    assert.equal(createdHomes.length, 0, "worker home must be removed when output.log cannot be persisted");
  } finally {
    const createdHomes = (await readdir(tempRoot))
      .filter((name) => name.startsWith(homePrefix) && !before.has(name));
    await Promise.all(createdHomes.map((name) => rm(path.join(tempRoot, name), { recursive: true, force: true })));
    await rm(root, { recursive: true, force: true });
  }
});
