import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import { describe, expect, it } from "vitest";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

describe("PhoneLink store loader build (#2147)", () => {
  it("boots without a request path for downloading /phone-app/ files", async () => {
    const outDir = mkdtempSync(path.join(os.tmpdir(), "kollab-store-loader-"));
    const previousStoreBuild = process.env.KOLLAB_STORE_BUILD;
    process.env.KOLLAB_STORE_BUILD = "1";

    try {
      await build({
        root: frontendRoot,
        configFile: path.join(frontendRoot, "vite.config.ts"),
        mode: "phone-loader",
        build: { outDir, emptyOutDir: true },
      });

      const loader = readFileSync(path.join(outDir, "out.js"), "utf8");
      expect(loader).not.toContain("/phone-app/");
    } finally {
      if (previousStoreBuild === undefined) delete process.env.KOLLAB_STORE_BUILD;
      else process.env.KOLLAB_STORE_BUILD = previousStoreBuild;
      rmSync(outDir, { recursive: true, force: true });
    }
  }, 30_000);
});
