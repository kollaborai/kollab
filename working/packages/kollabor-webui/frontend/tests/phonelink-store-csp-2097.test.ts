import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

type MobileConfig = {
  app: {
    security: {
      csp: string;
      dangerousDisableAssetCspModification: string[];
    };
  };
};

const ios = JSON.parse(
  readFileSync(new URL("../../../../desktop/src-tauri/tauri.ios.conf.json", import.meta.url), "utf8"),
) as MobileConfig;
const android = JSON.parse(
  readFileSync(new URL("../../../../desktop/src-tauri/tauri.android.conf.json", import.meta.url), "utf8"),
) as MobileConfig;

function sources(csp: string, directive: string): string[] {
  const value = csp
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${directive} `));
  return value?.split(/\s+/).slice(1) ?? [];
}

describe("phone store Content Security Policy (#2097)", () => {
  it("uses the same CSP on iOS and Android", () => {
    expect(ios.app.security.csp).toBe(android.app.security.csp);
  });

  it("keeps executable content and frames on the bundled app origin", () => {
    const { csp } = ios.app.security;
    // The encryption library behind pairing is WebAssembly (#3309). JavaScript eval stays blocked.
    expect(sources(csp, "script-src")).toEqual(["'self'", "'wasm-unsafe-eval'"]);
    expect(csp).not.toContain("'unsafe-eval'");
    expect(sources(csp, "object-src")).toEqual(["'none'"]);
    expect(sources(csp, "base-uri")).toEqual(["'none'"]);
    expect(sources(csp, "frame-src")).toEqual(["'none'"]);
  });

  it("allows secure relay traffic without broad HTTP or WebSocket sources", () => {
    const connect = sources(ios.app.security.csp, "connect-src");
    expect(connect).toContain("https:");
    expect(connect).toContain("wss:");
    expect(connect).toContain("ipc:");
    expect(connect).toContain("http://ipc.localhost");
    expect(connect).not.toContain("http:");
    expect(connect).not.toContain("ws:");
  });

  it("preserves runtime style injection in the packaged WebView", () => {
    expect(ios.app.security.dangerousDisableAssetCspModification).toEqual(["style-src"]);
    expect(android.app.security.dangerousDisableAssetCspModification).toEqual(["style-src"]);
    expect(sources(ios.app.security.csp, "style-src")).toContain("'unsafe-inline'");
  });
});
