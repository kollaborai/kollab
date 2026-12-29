// What a browser suite leaves behind when it stops in the middle: its folder then holds each page that was still open.
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const seen = new WeakMap(); // page -> what went wrong on it, and the requests without an answer

export function watchPage(page) {
  const wrong = [];
  const open = new Set();
  seen.set(page, { wrong, open });
  page.on("pageerror", (error) => wrong.push(`error: ${error.message}`));
  page.on("console", (message) => { if (message.type() === "error") wrong.push(`console: ${message.text()}`); });
  page.on("request", (request) => open.add(request));
  page.on("requestfinished", (request) => open.delete(request));
  page.on("requestfailed", (request) => {
    open.delete(request);
    wrong.push(`failed: ${request.url()} ${request.failure()?.errorText ?? ""}`);
  });
}

/** Saves the text and a picture of every open page. Never throws: the suite's own error is the one to report. */
export async function saveOpenPages(browser, folder) {
  const pages = browser.contexts().flatMap((context) => context.pages());
  if (!pages.length) return;
  const file = (index, ending) => path.join(folder, `page-${index + 1}.${ending}`);
  try {
    await mkdir(folder, { recursive: true });
    await Promise.all(pages.map(async (page, index) => {
      const { wrong = [], open = [] } = seen.get(page) ?? {};
      const waiting = [...open].map((request) => `no answer: ${request.url()}`);
      // The text first: the picture makes the browser draw, and that can change what the page shows.
      const text = await page.locator("body").innerText({ timeout: 10_000 }).catch((error) => `no text: ${error.message}`);
      await writeFile(file(index, "txt"), [page.url(), ...wrong, ...waiting, "", text, ""].join("\n"));
      await page.screenshot({ path: file(index, "png"), timeout: 10_000 });
    }).map((saved) => saved.catch((error) => console.error(`A page was not saved: ${error.message}`))));
  } catch (error) {
    console.error(`The open pages were not saved: ${error.message}`);
  }
}
