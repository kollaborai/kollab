import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

describe("PhoneLink store pairing approval (#2147)", () => {
  it("keeps the approval code visible after the packaged app starts", () => {
    const source = readFileSync(new URL("../src/phonelink/loader/main.ts", import.meta.url), "utf8");
    const callback = source.match(
      /const phoneTransport = new PhoneTransport\(identity, \(state, code(?:, gate)?\) => \{([\s\S]*?)\n    \}\);/,
    )?.[1];
    expect(callback).toBeTruthy();

    const calls: unknown[][] = [];
    const root = { hidden: false };
    const runCallback = new Function(
      "state",
      "code",
      "connectionState",
      "failed",
      "root",
      "appLoaded",
      "screen",
      "showOffline",
      "showConnecting",
      "loadApp",
      "shell",
      "banner",
      "fingerprint",
      "notifyPhoneAppLinkState",
      callback!,
    ) as (
      ...args: unknown[]
    ) => void;

    runCallback(
      "approval",
      "PAIR-CODE",
      "connecting",
      false,
      root,
      false,
      (...args) => calls.push(["screen", ...args]),
      () => calls.push(["offline"]),
      () => calls.push(["connecting"]),
      () => calls.push(["load"]),
      { replaceChildren: () => calls.push(["clear-shell"]) },
      (message) => calls.push(["banner", message]),
      "AB12 CD34",
      () => calls.push(["link-state"]),
    );

    expect(root.hidden).toBe(true);
    expect(calls).toContainEqual([
      "screen",
      "Approve this phone in PhoneLink on your computer. Check that the codes match.",
      { code: "PAIR-CODE", fingerprint: "AB12 CD34" },
    ]);
  });
});
