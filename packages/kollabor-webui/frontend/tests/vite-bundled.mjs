/**
 * Wait until Vite has scanned a page's dependencies and written their bundles, for as long as a busy computer takes.
 * A page that opens sooner spends its own limits on that (#2363), and a server that closes sooner still writes to its
 * cache folder after that was removed (#2968).
 */
export async function viteBundled(server) {
  const optimizer = server.environments.client.depsOptimizer;
  await optimizer?.scanProcessing;
  await Promise.all((optimizer?.metadata.depInfoList ?? []).map((dep) => dep.processing));
}
