import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

const builder = readFileSync(new URL("../scripts/build-store.mjs", import.meta.url), "utf8");
const vite = readFileSync(new URL("../vite.config.ts", import.meta.url), "utf8");

describe("PhoneLink store app packaging (#2147)", () => {
  it("reads the filename emitted for each Vite build mode", () => {
    assert.match(vite, /fileName: mode === "phone-app" \? "phone-app\.js" : \(\) => "out\.js"/);
    assert.match(builder, /readFileSync\(path\.join\(scratch,\s*mode === "phone-app" \? "phone-app\.js" : "out\.js"\)\)/);
  });

  it("copies file chunks as well as asset directories into the packaged app", () => {
    assert.match(vite, /codeSplitting: true/);
    assert.match(vite, /chunkFileNames: "\[name\]-\[hash\]\.js"/);
    assert.match(builder, /assets: files\.filter\(\(entry\) => !entry\.isFile\(\) \|\| \(entry\.name !==/);
    assert.match(builder, /cpSync\(path\.join\(scratch, asset\), path\.join\(appDir, asset\), \{ recursive: true \}\)/);
  });
});
