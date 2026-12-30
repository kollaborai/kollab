import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { mkdtemp, readdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { PassThrough } from "node:stream";
import test from "node:test";
import { runBrowserSuites } from "../scripts/browser-acceptance-runner.mjs";

async function runStubSuite(exitCode) {
  const tempRoot = process.platform === "linux" ? "/tmp" : os.tmpdir();
  const root = await mkdtemp(path.join(tempRoot, "issue-2008-runner-test-"));
  const script = path.join(root, "stub.mjs");
  const suiteName = `issue-2008-${process.pid}`;
  const homePrefix = `kb-${suiteName}-`;
  const before = new Set(await readdir(tempRoot));
  await writeFile(script, `process.exit(${exitCode});\n`);
  try {
    const [result] = await runBrowserSuites({
      suites: [{ name: suiteName, script }],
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
  const suiteName = `issue-2008-artifact-write-${process.pid}`;
  const homePrefix = `kb-${suiteName}-`;
  const before = new Set(await readdir(tempRoot));
  await writeFile(script, `import { rm } from "node:fs/promises"; await rm(process.env.KOLLAB_BROWSER_ARTIFACT_DIR, { recursive: true, force: true });\n`);
  try {
    await assert.rejects(runBrowserSuites({
      suites: [{ name: suiteName, script }],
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

test("browser runner removes a skipped worker home when output artifact persistence fails", async () => {
  const tempRoot = process.platform === "linux" ? "/tmp" : os.tmpdir();
  const root = await mkdtemp(path.join(tempRoot, "issue-2008-skip-artifact-write-test-"));
  const homePrefix = `kb-issue-2008-skip-artifact-write-${process.pid}-`;
  const before = new Set(await readdir(tempRoot));
  const childScript = path.join(root, "unused.mjs");
  await writeFile(childScript, "\n");
  const children = [];
  const spawnChild = () => {
    const child = new EventEmitter();
    child.pid = 1;
    child.stdout = new PassThrough();
    child.stderr = new PassThrough();
    children.push(child);
    return child;
  };
  try {
    await assert.rejects(runBrowserSuites({
      suites: [
        { name: `issue-2008-timeout-${process.pid}`, script: childScript },
        { name: `issue-2008-skipped-${process.pid}`, script: childScript },
      ],
      workers: 2,
      timeoutMs: 10,
      graceMs: 1,
      pollIntervalMs: 1,
      root,
      artifacts: root,
      spawnChild,
      signalGroup: (child) => {
        child.emit("exit", null, "SIGTERM");
        child.emit("close");
        return { sent: true };
      },
      groupExists: () => false,
      prepareWorkspace: async ({ suite, artifacts }) => {
        if (suite.name === `issue-2008-skipped-${process.pid}`) await new Promise((resolve) => setTimeout(resolve, 50));
        const home = await mkdtemp(path.join(tempRoot, `${homePrefix}${suite.name}-`));
        const suiteArtifacts = suite.name === `issue-2008-skipped-${process.pid}`
          ? path.join(root, "missing-parent", "artifacts")
          : await mkdtemp(path.join(artifacts, `${suite.name}-`));
        return { suiteArtifacts, home };
      },
    }), { code: "ENOENT" });
    const createdHomes = (await readdir(tempRoot))
      .filter((name) => name.startsWith(homePrefix) && !before.has(name));
    assert.equal(createdHomes.length, 0, "skipped worker home must be removed when output.log cannot be persisted");
  } finally {
    for (const child of children) {
      child.stdout.destroy();
      child.stderr.destroy();
    }
    const createdHomes = (await readdir(tempRoot))
      .filter((name) => name.startsWith(homePrefix) && !before.has(name));
    await Promise.all(createdHomes.map((name) => rm(path.join(tempRoot, name), { recursive: true, force: true })));
    await rm(root, { recursive: true, force: true });
  }
});
