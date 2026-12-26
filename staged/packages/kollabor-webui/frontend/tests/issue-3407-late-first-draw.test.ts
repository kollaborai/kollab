// @vitest-environment jsdom
import { transformWithOxc } from "vite";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import source from "../src/phonelink/loader/main.ts?raw";

const part = (name: string) => source.match(new RegExp(`async function ${name}\\([\\s\\S]*?\\n\\}\\n`))?.[0] ?? "";

/** Runs one of the loader's functions. A store build is made at compile time, so the module itself starts the other loader here. */
async function run(name: string, scope: Record<string, unknown> = {}): Promise<unknown> {
  const { code } = await transformWithOxc(["appDrawn", "loadBundledPhoneApp", "demoMain"].map(part).join("\n"), "loader.ts");
  const names = Object.keys(scope);
  return new Function(...names, `${code}\nreturn ${name}(document.getElementById("root"));`)(...names.map((key) => scope[key]));
}

describe("the phone app shows when it is drawn, however busy the phone is (#3407)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    document.body.innerHTML = '<div id="root"></div>';
    // The stylesheet and the script load at once; the app is drawn when a test says so.
    vi.spyOn(document.head, "append").mockImplementation((element) => {
      (element as HTMLElement).onload?.(new Event("load"));
    });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("waits for an app that is drawn a second after its script has loaded", async () => {
    const start = run("loadBundledPhoneApp").then(() => "shown", (error: Error) => error.message);
    setTimeout(() => document.getElementById("root")!.append("app", document.createElement("div")), 1000);
    await vi.advanceTimersByTimeAsync(1500);
    expect(await Promise.race([start, Promise.resolve("still waiting")])).toBe("shown");
  });

  it("says so when the app is never drawn", async () => {
    const start = run("loadBundledPhoneApp").then(() => "shown", (error: Error) => error.message);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(await start).toMatch(/did not render/);
  });

  it("leaves the error on the screen when the demo cannot start", async () => {
    const shown: string[] = [];
    vi.useRealTimers();
    await run("demoMain", {
      shell: document.createElement("div"),
      // The demo's own code cannot be imported here, which is the failure this test needs.
      screen: () => shown.push("error"),
      banner: () => shown.push("demo bar"),
      demoPairAction: () => undefined,
    });
    expect(shown.at(-1)).toBe("error");
  });
});
