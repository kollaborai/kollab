import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { gunzipSync, gzipSync } from "node:zlib";

const frontend = path.dirname(path.dirname(fileURLToPath(import.meta.url)));

function phoneAppColdBootGzipBytes(app: string): number {
  const modules = new Set<string>();
  let bytes = 0;

  function visit(name: string): void {
    if (modules.has(name)) return;
    modules.add(name);
    const source = name === "phone-app.js"
      ? gunzipSync(readFileSync(path.join(app, "phone-app.js.gz")))
      : readFileSync(path.join(app, name));
    bytes += gzipSync(source, { level: 9 }).length;
    const code = source.toString("utf8");
    for (const match of code.matchAll(/\b(?:import|export)(?!\s*\()\s*(?:[^;"']*?\s*from\s*)?["']([^"']+\.js)["']/g)) {
      const specifier = match[1];
      if (specifier.startsWith(".")) visit(path.posix.normalize(path.posix.join(path.posix.dirname(name), specifier)));
    }
  }

  visit("phone-app.js");
  const css = readFileSync(path.join(app, "phone-app.css"));
  return bytes + gzipSync(css, { level: 9 }).length;
}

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
    const coldBootBytes = phoneAppColdBootGzipBytes(app);
    assert.ok(
      coldBootBytes < 1_000_000,
      `cold phone app static modules and CSS must be under 1 MB gzipped (got ${coldBootBytes} bytes)`,
    );
    assert.ok(statSync(core).size > 0, "compressed phone app entry must be packaged");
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
