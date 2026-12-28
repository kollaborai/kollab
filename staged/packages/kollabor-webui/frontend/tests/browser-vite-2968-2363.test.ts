// The Vite servers that the browser suites start: each has a cache folder of its own (#2968), and the chat store
// harness opens its page only when Vite has done its work for it (#2363).
import { existsSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { expect, it, vi } from "vitest";
import { startChatStoreVite } from "./acceptance/chat-store-browser.mjs";
import { openVite } from "./learn-browser-acceptance.mjs";
import { viteBundled } from "./vite-bundled.mjs";

it("two servers at once share no cache folder, and each removes its own", async () => {
  const servers = await Promise.all([openVite(), openVite()]);
  const folders = servers.map(({ server }) => server.config.cacheDir);
  await Promise.all(servers.map(({ server }) => server.close()));

  expect(folders[0]).not.toBe(folders[1]);
  expect(folders.filter(existsSync)).toEqual([]);
});

it.each([
  ["whose settings are refused", () => openVite({ configLoader: "no such loader" as never })],
  ["whose page does not exist", () => startChatStoreVite("no-such-page")],
])("a server %s leaves no folder behind", async (_, start) => {
  const folder = mkdtempSync(path.join(tmpdir(), "kollab-vite-test-"));
  vi.stubEnv("TMPDIR", folder);
  try {
    await expect(start()).rejects.toThrow();
    expect(readdirSync(folder)).toEqual([]);
  } finally {
    vi.unstubAllEnvs();
    rmSync(folder, { recursive: true, force: true });
  }
});

it("the chat store page finds every dependency bundled and its script transformed", async () => {
  const { vite, close } = await startChatStoreVite("turn-settle");
  const { depsOptimizer, moduleGraph } = vite.environments.client;
  const script = await moduleGraph.getModuleByUrl("/tests/acceptance/turn-settle.fixture.tsx");
  const { optimized, discovered } = depsOptimizer!.metadata;
  const folder = vite.config.cacheDir;
  await close();

  expect(Object.keys(optimized)).toContain("react");
  expect(Object.keys(discovered)).toEqual([]);
  expect(script?.transformResult?.code).toBeTruthy();
  expect(existsSync(folder)).toBe(false);
});

it("waits for a dependency that is found while an earlier one is bundled", async () => {
  const [first, late] = [Promise.withResolvers<void>(), Promise.withResolvers<void>()];
  const depInfoList = [{ processing: first.promise }];
  const settled = () => new Promise((resolve) => setImmediate(resolve)); // everything that could go on by now did
  let ready = false;
  const wait = viteBundled({ environments: { client: { depsOptimizer: { metadata: { depInfoList } } } } }).then(() => { ready = true; });
  await settled();
  depInfoList.push({ processing: late.promise });
  first.resolve();
  await settled();

  expect(ready).toBe(false);
  late.resolve();
  await wait;
});
