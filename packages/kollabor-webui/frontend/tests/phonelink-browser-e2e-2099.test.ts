import { spawnSync } from "node:child_process";
import { chmodSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

const testDirectory = path.dirname(fileURLToPath(import.meta.url));

test("PhoneLink browser proof starts its harness with the PYTHON override", () => {
  const scratch = mkdtempSync(path.join(os.tmpdir(), "phonelink-python-"));
  const pathBin = path.join(scratch, "path-bin");
  const overrideBin = path.join(scratch, "override-bin");
  const marker = path.join(scratch, "selected-interpreter");
  mkdirSync(pathBin);
  mkdirSync(overrideBin);

  const probe = (name: string) => `#!/bin/sh\nprintf '%s' '${name}' > "$PROBE_MARKER"\n`;
  const pathPython = path.join(pathBin, "python");
  const overridePython = path.join(overrideBin, "python");
  writeFileSync(pathPython, probe("PATH python"));
  writeFileSync(overridePython, probe("PYTHON override"));
  chmodSync(pathPython, 0o755);
  chmodSync(overridePython, 0o755);

  try {
    const result = spawnSync(
      process.execPath,
      [path.join(testDirectory, "phonelink-browser-e2e.mjs")],
      {
        encoding: "utf8",
        env: {
          ...process.env,
          HOME: scratch,
          KOLLAB_NO_KEYRING: "1",
          PATH: pathBin,
          PYTHON: overridePython,
          PROBE_MARKER: marker,
        },
        timeout: 30_000,
      },
    );

    expect(result.error).toBeUndefined();
    expect(readFileSync(marker, "utf8")).toBe("PYTHON override");
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}, 30_000);
