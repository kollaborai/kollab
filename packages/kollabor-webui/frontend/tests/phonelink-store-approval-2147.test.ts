import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

describe("PhoneLink store pairing approval (#2147)", () => {
  it("keeps the approval code visible after the packaged app starts", () => {
    const source = readFileSync(new URL("../src/phonelink/loader/main.ts", import.meta.url), "utf8");
    const callback = source.match(
      /const phoneTransport = new PhoneTransport\(identity, \(state, code\) => \{([\s\S]*?)\n    \}\);/,
    )?.[1];
    expect(callback).toBeTruthy();

    const calls: unknown[][] = [];
    const runCallback = new Function(
      "state",
      "code",
      "running",
      "failed",
      "screen",
      "reconnecting",
      "banner",
      "fingerprint",
      callback!,
    ) as (
      state: string,
      code: string,
      running: boolean,
      failed: boolean,
      screen: (...args: unknown[]) => void,
      reconnecting: () => void,
      banner: (message: string) => void,
      fingerprint: string,
    ) => void;

    runCallback(
      "approval",
      "PAIR-CODE",
      true,
      false,
      (...args) => calls.push(["screen", ...args]),
      () => calls.push(["reconnecting"]),
      (message) => calls.push(["banner", message]),
      "AB12 CD34",
    );

    expect(calls).toContainEqual([
      "screen",
      "Approve this phone in PhoneLink on your computer. Check that the codes match.",
      { code: "PAIR-CODE", fingerprint: "AB12 CD34" },
    ]);
  });
});
