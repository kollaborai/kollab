import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { KollabLogo } from "../src/components/icons/kollab-logo";

const source = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const app = source("../src/App.tsx");
const appMain = source("../src/phonelink/app-main.tsx");
const buildStore = source("../scripts/build-store.mjs");
const loader = source("../src/phonelink/loader/main.ts");
const browserProof = source("./phonelink-store-app-2147-browser-proof.mjs");

describe("PhoneLink store screenshot feedback regressions (#2147)", () => {
  it("loads the app stylesheet from the packaged phone app", () => {
    expect(appMain).toContain('import "@/styles.css";');
    expect(buildStore).toContain('writeFileSync(path.join(appDir, "phone-app.css"), app.css);');
    expect(loader).toContain('style.href = "./dist/phonelink/app/phone-app.css";');
  });

  it("waits for the packaged stylesheet before loading the app script", () => {
    const storeMain = loader.match(
      /async function storeMain\(\) \{([\s\S]*?)\n\}\n\nif \(__KOLLAB_STORE_BUILD__\)/,
    )?.[1];
    expect(storeMain).toContain("await loadBundledPhoneApp(root);");
    const loadBundled = loader.match(/async function loadBundledPhoneApp\([\s\S]*?\n\}\n/)?.[0];
    expect(loadBundled).toBeTruthy();
    const stylesheetReady = loadBundled?.indexOf("style.onload =");
    const appScript = loadBundled?.indexOf('script.src = "./dist/phonelink/app/phone-app.js";');
    expect(stylesheetReady).toBeGreaterThanOrEqual(0);
    expect(appScript).toBeGreaterThan(stylesheetReady ?? -1);
  });

  it("renders the session mark from bundled vector markup", () => {
    const html = renderToStaticMarkup(<KollabLogo glass />);
    expect(html).toContain("<svg");
    expect(html).toContain("<canvas");
    expect(html).not.toMatch(/<img|\ssrc=/);
  });

  it("skips update checks and notices in store builds", () => {
    const updateCall = app.indexOf("api.checkForUpdate()");
    const effectStart = app.lastIndexOf("useEffect(() => {", updateCall);
    const effectEnd = app.indexOf("\n  }, []);", updateCall);
    const startupCheck = effectStart >= 0 && effectEnd >= 0
      ? app.slice(effectStart, effectEnd + "\n  }, []);".length)
      : undefined;
    expect(startupCheck).toBeTruthy();
    expect(startupCheck).toMatch(/if\s*\(__KOLLAB_STORE_BUILD__\)\s*return/);
    expect(app).toMatch(/\{!__KOLLAB_STORE_BUILD__ && \(shouldShowUpdateNotice\(\{[\s\S]*?\}\) \|\| desktopUpdateProgress\) \?/);
    expect(app).toContain("dismissedVersion: updateInfo?.dismissed_version ?? null");
    expect(app).toContain("snoozedVersion: updateInfo?.snoozed_version ?? null");
  });

  it("keeps the app hidden while the store connection is offline", () => {
    const storeMain = loader.match(
      /async function storeMain\(\) \{([\s\S]*?)\n\}\n\nif \(__KOLLAB_STORE_BUILD__\)/,
    )?.[1];
    expect(storeMain).toBeTruthy();
    expect(loader).toContain('const STORE_OFFLINE_MESSAGE = "Your computer is offline. Reconnect it to start a session.";');
    expect(storeMain).toMatch(/root\.hidden = true/);
    expect(storeMain).toMatch(/if \(state === "offline"\) \{\s*showOffline\(\);/);
    expect(storeMain).toMatch(/state === "connected"[\s\S]*?loadApp\(\)/);
  });

  it("captures the offline view at desktop, 820px, and 390px in both themes", () => {
    expect(browserProof).toContain('{ label: "desktop", width: 1280, height: 900 }');
    expect(browserProof).toContain('{ label: "820", width: 820, height: 1180 }');
    expect(browserProof).toContain('{ label: "390", width: 390, height: 844 }');
    expect(browserProof).toContain('["dark", "light"]');
    expect(browserProof).toContain("Your computer is offline.");
    expect(browserProof).toContain("root.children === 0");
  });
});
