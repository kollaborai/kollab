import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

// #2156 must unpair while the computer is offline, and #2147 keeps one clear offline
// screen at launch: the bundled app never mounts with no data behind it.
const loader = readFileSync(new URL("../src/phonelink/loader/main.ts", import.meta.url), "utf8");
const storeMain =
  loader.match(/async function storeMain\(\) \{([\s\S]*?)\n\}\n\nif \(__KOLLAB_STORE_BUILD__\)/)?.[1] ?? "";

describe("store app offline at launch (#2156)", () => {
  it("never mounts the app when the computer is offline", () => {
    const offlineState = storeMain.match(/if \(state === "offline"\) \{([\s\S]*?)\n      \}/)?.[1];
    const connectFailure = storeMain.match(/phoneTransport\.connect\(\)\.catch\(\(\) => \{([\s\S]*?)\n    \}\);/)?.[1];
    expect(offlineState).toBeTruthy();
    expect(connectFailure).toBeTruthy();
    expect(offlineState).not.toMatch(/loadApp/);
    expect(connectFailure).not.toMatch(/loadApp/);
  });

  it("offers Unpair This Phone on the offline screen with the offline erase copy", () => {
    expect(storeMain).toMatch(/screen\(connectionText\(transport\), \{ retry: true, unpair: true \}\)/);
    expect(loader).toMatch(/OFFLINE_UNPAIR_MESSAGE/);
    expect(loader).toMatch(/erasePhoneData\(false\)/);
  });
});
