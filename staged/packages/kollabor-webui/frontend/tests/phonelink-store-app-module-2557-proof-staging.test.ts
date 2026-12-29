import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const proofSource = readFileSync(
  new URL("./phonelink-store-app-module-2557-browser-proof.mjs", import.meta.url),
  "utf8",
);

it("builds and serves the generated phone app without the store output directory", () => {
  expect(proofSource).toMatch(/mkdtemp[\s\S]*tmpdir/);
  expect(proofSource).toContain("KOLLAB_PHONE_OUT");
  expect(proofSource).toContain('mode: "phone-app"');
  expect(proofSource).toContain("const root = isAppAsset ? appRoot : mobileRoot");
  expect(proofSource).not.toContain('path.join(mobileRoot, "dist/phonelink/app")');
});
