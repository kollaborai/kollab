// #2742: prove the Agents library shows the singular heading for one bundled persona.
// Run from packages/kollabor-webui/frontend after `npm run build`:
//   node tests/agent-library-singular-count-2742.browser.mjs <output folder>
import assert from "node:assert/strict";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { preview } from "vite";

import { launchAcceptanceBrowser, makeFixtures, openPage } from "./learn-browser-acceptance.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const screenshotName = "agent-library-singular-count-2742.png";

async function main() {
  const outputDir = process.argv[2];
  if (!outputDir) {
    throw new Error("Usage: node tests/agent-library-singular-count-2742.browser.mjs <output folder>");
  }
  if (!existsSync(path.join(frontendRoot, "dist", "index.html"))) {
    throw new Error("Built frontend is missing; run `npm run build` before this browser proof.");
  }
  mkdirSync(outputDir, { recursive: true });

  const server = await preview({
    root: frontendRoot,
    configFile: path.join(frontendRoot, "vite.config.ts"),
    preview: { host: "127.0.0.1", port: 0, strictPort: false },
  });
  let browser;
  let view;
  try {
    const address = server.httpServer.address();
    if (!address || typeof address === "string") throw new Error("Vite preview did not expose a local listener.");
    const baseUrl = `http://127.0.0.1:${address.port}`;
    browser = await launchAcceptanceBrowser();
    const fixtures = makeFixtures();
    let rosterRequests = 0;
    const stagedFixtures = {
      ...fixtures,
      async respond(route) {
        const request = route.request();
        const url = new URL(request.url());
        const endpoint = url.pathname.replace(/^\/api(?=\/)/, "");
        if (request.method() === "GET" && endpoint === "/rosters") {
          rosterRequests += 1;
          return route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              workspace: "/learn-demo",
              default: "folder-default",
              rosters: [{
                name: "folder-default",
                display_name: "Folder Default",
                description: "",
                avatar: { kind: "gem" },
                source: "bundled",
                path: "bundles/rosters/folder-default",
                personas: [{
                  name: "coder",
                  roster: "folder-default",
                  display_name: "Coder",
                  avatar: { kind: "gem" },
                  color: [36, 117, 190],
                  agent: "coder",
                  role: "Writes code",
                  personality: "",
                  skills: [],
                  profile: "",
                  prompt: "",
                  caste: "builder",
                  role_aliases: [],
                }],
              }],
              problems: [],
            }),
          });
        }
        return fixtures.respond(route);
      },
    };

    view = await openPage(browser, baseUrl, stagedFixtures);
    await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
    await view.page.getByRole("button", { name: "Agents", exact: true }).click();

    const singularLabel = view.page.getByText("Bundled · 1 Agent · Folder Default", { exact: true });
    await singularLabel.waitFor({ state: "visible", timeout: 10_000 });
    assert.equal(rosterRequests > 0, true, "the browser loaded the staged bundled roster");
    assert.equal(await view.page.getByText("Bundled · 1 Agents · Folder Default", { exact: true }).count(), 0);
    await view.page.getByRole("dialog").screenshot({
      path: path.join(outputDir, screenshotName),
      animations: "disabled",
    });
    assert.deepEqual(view.pageErrors, []);
    assert.deepEqual(view.externalRequests, []);
    console.log(`Agent library singular count browser proof passed; screenshot: ${screenshotName}`);
  } finally {
    await view?.context.close();
    await browser?.close();
    await new Promise((resolve) => server.httpServer.close(resolve));
  }
}

if (process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url) {
  main().catch((error) => {
    console.error(error.stack ?? error);
    process.exitCode = 1;
  });
}
