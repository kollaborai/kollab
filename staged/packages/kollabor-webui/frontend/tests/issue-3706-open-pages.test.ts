import { mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { runBrowserSuites } from "../scripts/browser-acceptance-runner.mjs";
import { launchAcceptanceBrowser, openPage } from "./learn-browser-acceptance.mjs";

const launch = vi.hoisted(() => vi.fn());
vi.mock("playwright-core", () => ({ chromium: { launch } }));

let folder: string;
beforeEach(async () => {
  folder = await mkdtemp(path.join(os.tmpdir(), "kollab-open-pages-"));
  vi.stubEnv("KOLLAB_BROWSER_ARTIFACT_DIR", folder);
});
afterEach(async () => {
  vi.unstubAllEnvs();
  await rm(folder, { recursive: true, force: true });
});

type Heard = Record<string, (what: unknown) => void>;

/** A stand-in for a browser with one page. `heard` tells the page's listeners something. */
function browserWithPage(show: { text?: () => Promise<string>; picture?: () => Promise<void> } = {}) {
  const heard: Heard = {};
  const page = {
    setDefaultTimeout: vi.fn(), route: vi.fn(), url: () => "http://127.0.0.1:5173/",
    on: (event: string, listener: (what: unknown) => void) => {
      const before = heard[event];
      heard[event] = (what) => { before?.(what); listener(what); };
    },
    locator: () => ({ innerText: show.text ?? (async () => "Code Editor is loading") }),
    screenshot: vi.fn(async ({ path: file }: { path: string }) => { await show.picture?.(); await writeFile(file, "picture"); }),
  };
  const pages: unknown[] = [];
  let opened = (_page: unknown) => {};
  const context = {
    addInitScript: vi.fn(), pages: () => pages,
    on: (event: string, listener: typeof opened) => { if (event === "page") opened = listener; },
    newPage: async () => { pages.push(page); opened(page); return page; },
  };
  const close = vi.fn(async () => { pages.length = 0; });
  launch.mockResolvedValue({
    newContext: async () => context, contexts: () => [context], close,
    async newPage() { return (await this.newContext()).newPage(); }, // as in Playwright
  });
  return { heard, close, pages };
}

const request = (url: string, failure?: string) => ({ url: () => url, failure: () => (failure ? { errorText: failure } : null) });

it("keeps the picture, the text and the open requests of a page that is still open", async () => {
  const { heard, close } = browserWithPage();
  const browser = await launchAcceptanceBrowser();
  await openPage(browser, "http://127.0.0.1:5173", {} as never);
  const answered = request("http://127.0.0.1:5173/answered.js"), lost = request("http://127.0.0.1:5173/lost.js", "net::ERR_FAILED");
  heard.request(answered);
  heard.request(lost);
  heard.request(request("http://127.0.0.1:5173/never.js"));
  heard.requestfinished(answered);
  heard.requestfailed(lost);
  heard.pageerror(new Error("the editor broke"));
  await browser.close();

  expect(await readFile(path.join(folder, "open-pages/page-1.png"), "utf8")).toBe("picture");
  const note = await readFile(path.join(folder, "open-pages/page-1.txt"), "utf8");
  expect(note).toContain("Code Editor is loading");
  expect(note).toMatch(/no answer: .*never\.js/);
  expect(note).toMatch(/failed: .*lost\.js net::ERR_FAILED/);
  expect(note).toContain("the editor broke");
  expect(note).not.toContain("answered.js");
  expect(close).toHaveBeenCalledTimes(1);
});

it("says what went wrong also on a page that the suite opened itself", async () => {
  const { heard } = browserWithPage();
  const browser = await launchAcceptanceBrowser();
  await browser.newPage();
  heard.pageerror?.(new Error("the editor broke"));
  heard.request?.(request("http://127.0.0.1:5173/never.js"));
  await browser.close();
  const note = await readFile(path.join(folder, "open-pages/page-1.txt"), "utf8");
  expect(note).toContain("the editor broke");
  expect(note).toMatch(/no answer: .*never\.js/);
});

it("closes the browser also when the page does not answer", async () => {
  const gone = async () => { throw new Error("Timeout 10000ms exceeded."); };
  const { close } = browserWithPage({ text: gone, picture: gone });
  const browser = await launchAcceptanceBrowser();
  await openPage(browser, "http://127.0.0.1:5173", {} as never);
  await browser.close();
  expect(await readFile(path.join(folder, "open-pages/page-1.txt"), "utf8")).toContain("Timeout 10000ms exceeded.");
  expect(close).toHaveBeenCalledTimes(1);
});

it.each([["every page is closed", true], ["nobody asked for a folder", false]])("leaves nothing when %s", async (_why, closed) => {
  const { pages } = browserWithPage();
  if (!closed) vi.stubEnv("KOLLAB_BROWSER_ARTIFACT_DIR", "");
  const browser = await launchAcceptanceBrowser();
  await openPage(browser, "http://127.0.0.1:5173", {} as never);
  if (closed) pages.length = 0;
  await browser.close();
  expect(await readdir(folder)).toEqual([]);
});

it("the runner keeps the pages of a failed suite and removes those of a passed one", async () => {
  const script = path.join(folder, "suite.mjs");
  await writeFile(script, `
    import { mkdirSync, writeFileSync } from "node:fs";
    const pages = process.env.KOLLAB_BROWSER_ARTIFACT_DIR + "/open-pages";
    mkdirSync(pages); writeFileSync(pages + "/page-1.png", "picture");
    if (process.env.HOME.includes("bad-")) process.exitCode = 3;
  `);
  const suites = [{ name: "bad", script }, { name: "good", script }];
  const [bad, good] = await runBrowserSuites({ suites, workers: 2, timeoutMs: 10_000, root: folder, artifacts: folder });
  expect(await readdir(bad.artifacts)).toEqual(["open-pages", "output.log"]);
  expect(await readdir(good.artifacts)).toEqual(["output.log"]);
});
