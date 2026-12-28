import { spawnSync } from "node:child_process";
import { mkdir, readdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const testsRoot = path.join(frontendRoot, "tests");
const screenshotDir = path.resolve(
  process.env.KOLLAB_STORE_PROOF_SHOTS ?? path.join(frontendRoot, "dist/phonelink-store-proof"),
);
const proofs = (await readdir(testsRoot))
  .filter((name) => /^phonelink-store-.*-browser-proof\.mjs$/.test(name))
  .sort();

if (proofs.length === 0) throw new Error("No PhoneLink store browser proofs were found.");
await mkdir(screenshotDir, { recursive: true });

for (const proof of proofs) {
  console.log(`Running ${proof}`);
  const result = spawnSync(
    process.execPath,
    [path.join(testsRoot, proof), screenshotDir],
    { cwd: frontendRoot, env: process.env, stdio: "inherit" },
  );
  if (result.error) throw result.error;
  if (result.status !== 0) {
    process.exitCode = result.status ?? 1;
    break;
  }
}
