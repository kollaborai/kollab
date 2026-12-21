// Browser proof for #3058 against the real app and an isolated synthetic engine.
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite } from "./learn-browser-acceptance.mjs";

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../..");
const output = process.argv[2] || path.join(process.env.TMPDIR || "/tmp", "shots-3058");
const roles = path.join(repo, "bundles/agents");
const bundles = [];
const types = [];
for (const entry of await fs.readdir(roles, { withFileTypes: true })) {
  if (!entry.isDirectory() || entry.name.startsWith("_") || entry.name.startsWith(".") || entry.name === "system") continue;
  const dir = path.join(roles, entry.name);
  try { await fs.access(path.join(dir, "system_prompt.md")); } catch { continue; }
  let meta = {};
  try { meta = JSON.parse(await fs.readFile(path.join(dir, "agent.json"), "utf8")); } catch { /* optional */ }
  bundles.push({ name: entry.name, display_name: meta.display_name, division: meta.division });
  types.push({ slug: entry.name, name: meta.display_name || entry.name, description: meta.description || "", agents: 0, version: 1, updated_at: "", tools: meta.tools || ["*"], skills: meta.skills || [], section_order: [], enabled_sections: [], sections: [] });
}
const custom = { slug: "custom-type", name: "Custom Type", description: "No startable bundle", agents: 0, version: 1, updated_at: "", tools: [], skills: [], section_order: [], enabled_sections: [], sections: [] };
const json = (route, body) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
function fixture() {
  const base = makeFixtures({ poolEntries: [{ name: "Taken Name", identity: "Taken Name", active: true, available: false, pool: false }] });
  return {
    ...base,
    async respond(route) {
      const endpoint = new URL(route.request().url()).pathname.replace(/^\/api(?=\/)/, "");
      if (endpoint.startsWith("/agents/mine/")) {
        const name = decodeURIComponent(endpoint.slice("/agents/mine/".length));
        return json(route, { name, ...route.request().postDataJSON(), ref: `my-agents/${name}` });
      }
      if (endpoint === "/agents/bundles") return json(route, { bundles });
      if (endpoint === "/agent-types") return json(route, { types: [...types, custom], count: types.length + 1 });
      if (endpoint.startsWith("/agent-types/")) return json(route, types.find((type) => type.slug === decodeURIComponent(endpoint.slice(13))) || custom);
      return base.respond(route);
    },
  };
}
async function openBuilder(browser, baseUrl, width) {
  const view = await openPage(browser, baseUrl, fixture(), { viewport: { width, height: width === 390 ? 844 : 900 }, isMobile: width === 390 });
  view.page.setDefaultTimeout(60000);
  await view.page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  if (width === 390) await view.page.getByRole("button", { name: "Toggle Sidebar" }).first().click();
  await view.page.getByTestId("new-session-options").click();
  const dialog = view.page.getByRole("dialog", { name: "New Agent" });
  await dialog.getByRole("button", { name: /^Coder/ }).waitFor();
  assert.equal(await dialog.getByText("Custom Type", { exact: true }).count(), 0);
  return { ...view, dialog };
}

await fs.mkdir(output, { recursive: true });
const { server, baseUrl } = await openVite();
let browser;
try {
  browser = await launchAcceptanceBrowser();
  for (const width of [1280, 820, 390]) {
    const view = await openBuilder(browser, baseUrl, width);
    for (const selected of [false, true]) {
      if (selected) {
        await view.dialog.getByRole("button", { name: /^Coder/ }).click();
        await view.dialog.getByText(/Tools ·/).waitFor();
      }
      assert.equal(await view.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `page overflows at ${width}`);
      assert.equal(await view.dialog.evaluate((node) => node.scrollWidth <= node.clientWidth), true, `dialog overflows at ${width}`);
      await view.page.screenshot({ path: path.join(output, `${width}-${selected ? "selected" : "empty"}.png`), animations: "disabled" });
    }
    assert.deepEqual(view.pageErrors, []);
    assert.deepEqual(view.externalRequests, []);
    await view.context.close();
  }
  for (const name of ["  Analytics Lead  ", ""]) {
    const view = await openBuilder(browser, baseUrl, 1280);
    await view.dialog.getByRole("button", { name: /^Coder/ }).click();
    await view.dialog.getByPlaceholder("Next Free Name").fill("Taken Name");
    assert.equal(await view.dialog.getByRole("button", { name: "Start Agent" }).isDisabled(), true);
    await view.dialog.getByPlaceholder("Next Free Name").fill(name);
    await view.dialog.getByRole("button", { name: "Start Agent" }).click();
    const body = await view.fixture.createRequest;
    assert.equal(body.agent, "coder");
    if (name) assert.equal(body.identity, "my-agents/analytics-lead");
    else assert.equal(Object.hasOwn(body, "identity"), false);
    await view.context.close();
  }
  console.log(`Browser proof passed: ${types.length} bundled Agent Types, 1 hidden fixture type; screenshots: ${output}`);
} finally {
  await browser?.close();
  await server.close();
}
