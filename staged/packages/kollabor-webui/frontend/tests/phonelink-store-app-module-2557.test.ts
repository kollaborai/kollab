import { readFileSync } from "node:fs";
import { transformWithOxc } from "vite";
import { describe, expect, it } from "vitest";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("PhoneLink store app loads the bundled phone app as a module (#2557)", () => {
  it("renders the bundled phone app after the phone connects", async () => {
    // vite builds phone-app.js as an ES module: it starts with `import`, so a browser
    // runs it only from a <script type="module">. As a classic script it throws, yet
    // the element's load event still fires and nothing renders.
    const phoneAppIsModule = /formats: \[mode === "phone-app" \? "es"/.test(read("../vite.config.ts"));
    expect(phoneAppIsModule).toBe(true);

    const source = read("../src/phonelink/loader/main.ts");
    const body = source.match(/const loadApp = async \(\) => \{([\s\S]*?)\n  \};\n/)?.[1];
    expect(body).toBeTruthy();
    // storeMain and the demo share the stylesheet + module script loader.
    const helper = source.match(/async function appDrawn\([\s\S]*?async function loadBundledPhoneApp\([\s\S]*?\n\}\n/)?.[0];
    expect(helper).toBeTruthy();

    const screens: unknown[][] = [];
    const scripts: { type?: string; src?: string }[] = [];
    const root = {
      hidden: true,
      children: [] as unknown[],
      querySelector() {
        return this.children[0] ?? null;
      },
    };
    const fakeDocument = {
      createElement: (tag: string) => ({ tag }) as Record<string, unknown>,
      head: {
        append(element: Record<string, unknown>) {
          if (element.tag === "script") {
            scripts.push(element);
            if (element.type === "module" || !phoneAppIsModule) root.children.push({ rendered: true });
          }
          (element.onload as () => void)();
        },
      },
    };
    const transport = { installFetch() {}, callPacket() {}, reportDiagnostic() {} };
    // The body carries TypeScript casts; strip them the way vite does.
    const { code } = await transformWithOxc(`${helper}\nconst run = async () => {${body}\n};`, "load-app.ts");

    const loadApp = new Function(
      "document",
      "window",
      "transport",
      "root",
      "shell",
      "screen",
      "banner",
      "showOffline",
      "showConnected",
      "connectionState",
      "appLoading",
      "appLoaded",
      "failed",
      `${code}\nreturn run();`,
    ) as (...args: unknown[]) => Promise<void>;

    await loadApp(
      fakeDocument,
      {},
      transport,
      root,
      { replaceChildren() {} },
      (...args: unknown[]) => screens.push(args),
      () => {},
      () => screens.push(["offline"]),
      () => { root.hidden = false; },
      "connected",
      false,
      false,
      false,
    );

    expect(scripts.map((script) => [script.src, script.type])).toEqual([
      ["./dist/phonelink/app/phone-app.js", "module"],
    ]);
    expect(screens).toEqual([]);
    expect(root.hidden).toBe(false);
  });
});
