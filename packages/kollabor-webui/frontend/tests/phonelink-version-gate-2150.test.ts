import { describe, expect, it } from "vitest";
import {
  APP_API_VERSION,
  MIN_HOST_API,
  MIN_HOST_VERSION,
  appTooOldMessage,
  detectStorePlatform,
  evaluateVersionGate,
  hostHas,
  hostTooOldMessage,
  storeUpdateUrl,
} from "../src/phonelink/version-gate";

describe("PhoneLink version gate (#2150)", () => {
  it("accepts a compatible host and preserves optional features", () => {
    expect(APP_API_VERSION).toBe(1);
    expect(MIN_HOST_API).toBe(1);
    const result = evaluateVersionGate({
      api_version: 1,
      min_client_api: 1,
      kollab_version: "0.30.0",
      features: ["chat-history"],
    });
    expect(result.outcome).toBe("compatible");
    expect(hostHas(result.features, "chat-history")).toBe(true);
    expect(hostHas(result.features, "terminal-mux")).toBe(false);
  });

  it("treats a missing host API field as API 0 and reports an old host", () => {
    const result = evaluateVersionGate(
      { kollab_version: "0.27.0" },
      { minHostApi: 1 },
    );
    expect(result.hostApiVersion).toBe(0);
    expect(result.outcome).toBe("host-too-old");
    expect(hostTooOldMessage(result.kollabVersion)).toBe(
      "Your computer runs Kollab 0.27.0. This app needs 0.33.0 or later. Open Kollab on your computer and press Update Now, then try again.",
    );
  });

  it("sends a computer without the version handshake to the update screen by default", () => {
    // Computers released before the handshake send no api_version, so they read as
    // API 0. The store app needs API 1, so they must get the update screen.
    const result = evaluateVersionGate({});
    expect(result.outcome).toBe("host-too-old");
    expect(hostTooOldMessage(result.kollabVersion)).toBe(
      "Your computer runs an older version of Kollab. This app needs 0.33.0 or later. Open Kollab on your computer and press Update Now, then try again.",
    );
    expect(evaluateVersionGate({ api_version: 1 }).outcome).toBe("compatible");
    // 0.33.0 is the first release whose computer sends api_version 1.
    expect(MIN_HOST_VERSION).toBe("0.33.0");
  });

  it("reports an app below the host's minimum API", () => {
    const result = evaluateVersionGate({ api_version: 1, min_client_api: 2 });
    expect(result.outcome).toBe("app-too-old");
    expect(appTooOldMessage).toBe(
      "Update Kollab in the App Store to keep using this computer.",
    );
  });

  it("opens the app in the phone's own store, and the support page elsewhere", () => {
    expect(storeUpdateUrl("android")).toBe(
      "https://play.google.com/store/apps/details?id=ai.kollabor.kollab",
    );
    expect(storeUpdateUrl("ios")).toBe("https://apps.apple.com/app/id6846615203");
    expect(storeUpdateUrl("other")).toBe("https://kollabor.ai/support");
    expect(detectStorePlatform("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X")).toBe("ios");
    expect(detectStorePlatform("Mozilla/5.0 (Linux; Android 15; Pixel 9)")).toBe("android");
  });
});
