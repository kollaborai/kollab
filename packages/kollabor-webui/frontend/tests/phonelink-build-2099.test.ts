import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const frontend = path.dirname(path.dirname(fileURLToPath(import.meta.url)));

test("PhoneLink production build keeps heavy views lazy and Monaco workers self-contained", () => {
  const out = mkdtempSync(path.join(tmpdir(), "kollab-phone-build-"));
  try {
    execFileSync(process.execPath, ["scripts/build.mjs", "--outDir", out], {
      cwd: frontend,
      stdio: "ignore",
    });

    const app = path.join(out, "phonelink", "app");
    const files = readdirSync(app);
    const core = path.join(app, "phone-app.js.gz");
    assert.ok(statSync(core).size < 1_000_000, "core phone app must be under 1 MB gzipped");
    assert.ok(files.some((name) => name.includes("CodeEditorView")), "Code view must be a lazy chunk");
    assert.ok(files.some((name) => name.includes("TerminalView")), "Terminal view must be a lazy chunk");
    assert.ok(files.some((name) => name.includes("GemStudio")), "Gem Studio must be a lazy chunk");
    assert.ok(!files.some((name) => /(?:editor|css|html|json|ts)\.worker-.*\.js/.test(name)));

    assert.ok(files.length > 3, "all app chunks must be packaged for manifest signing");
    assert.ok(files.length <= 512, "all app chunks must fit the signed manifest limit");
    for (const name of files) assert.match(name, /^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$/);
  } finally {
    rmSync(out, { recursive: true, force: true });
  }
});
