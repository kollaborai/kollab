import { mkdtempSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";

/**
 * A Vite server with a cache folder of its own, which goes when the server closes or does not start. Suites or checkouts
 * that share the dep-optimizer cache serialize their cold starts, reload mid-suite (#1022) and write over each other's
 * bundles, so that a page never loads (#2968).
 */
export async function ownViteServer(options) {
  // Keep helper-only subprocesses light; browser suites load Vite on demand.
  const { createServer } = await import("vite");
  const cacheDir = mkdtempSync(path.join(os.tmpdir(), "kollab-vite-cache-"));
  const removeCache = () => rmSync(cacheDir, { recursive: true, force: true });
  try {
    const server = await createServer({ ...options, cacheDir });
    const close = server.close.bind(server);
    server.close = () => close().finally(removeCache);
    return server;
  } catch (error) {
    removeCache();
    throw error;
  }
}

/**
 * Wait until Vite has scanned a page's dependencies and written their bundles, for as long as a busy computer takes.
 * A page that opens sooner spends its own limits on that (#2363), and a server that closes sooner still writes to its
 * cache folder after that was removed (#2968).
 */
export async function viteBundled(server) {
  const optimizer = server.environments.client.depsOptimizer;
  await optimizer?.scanProcessing;
  // A dependency can bring others: go on until a round finds nothing new.
  for (let known = -1, found; (found = optimizer?.metadata.depInfoList ?? []).length !== known; ) {
    known = found.length;
    await Promise.all(found.map((dep) => dep.processing));
  }
}
