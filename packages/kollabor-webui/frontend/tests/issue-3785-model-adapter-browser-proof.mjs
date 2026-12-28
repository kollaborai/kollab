// Model adapter installation at desktop, tablet and phone widths.
// Usage: node tests/issue-3785-model-adapter-browser-proof.mjs <output folder>
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { launchAcceptanceBrowser, makeFixtures, openPage, openVite, pickModel } from "./learn-browser-acceptance.mjs";

const output = process.argv[2];
if (!output) throw new Error("An output folder is required");
await fs.mkdir(output, { recursive: true });
const { server, baseUrl } = await openVite();
const browser = await launchAcceptanceBrowser();
try {
  for (const width of [1440, 820, 390]) {
    const session = { session_id: "adapter-proof", name: "Agent", agent: "coder", identity: "local-coder", profile: "review", model: "previous", workspace: "/work", active: true };
    const fixture = makeFixtures({ sessions: [session] });
    const respond = fixture.respond;
    let installed = false;
    let release;
    let attempts = 0;
    const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body), headers: { "access-control-allow-origin": "*" } });
    fixture.respond = async (route) => {
      const request = route.request();
      const endpoint = new URL(request.url()).pathname.replace(/^\/api(?=\/)/, "");
      if (endpoint === "/profiles") return json(route, { active: "review", profiles: [{ name: "review", provider: "anthropic", model: "previous" }, { name: "Codex", provider: "acp", model: "test-model" }] });
      if (endpoint === "/profiles/choices") return json(route, { choices: [{ profile: "review", provider: "anthropic", model: "previous", effort: "" }, { profile: "Codex", provider: "acp", model: "test-model", effort: "high" }], discovery: {} });
      if (endpoint.endsWith("/sessions/adapter-proof/profile") && request.method() === "POST") {
        if (!installed) return json(route, { detail: "Adapter missing", code: "adapter_not_found", adapter: "codex-cli" }, 503);
        session.profile = "Codex"; return json(route, session);
      }
      if (endpoint === "/profiles/acp/install" && request.method() === "POST") {
        assert.deepEqual(request.postDataJSON(), { adapter: "codex-cli" });
        attempts++;
        if (attempts === 1) { await new Promise((resolve) => { release = resolve; }); return json(route, { success: false, message: "Download failed" }); }
        installed = true; return json(route, { success: true });
      }
      if (endpoint.endsWith("/sessions/adapter-proof/panels/model/actions/pick")) {
        assert.deepEqual(request.postDataJSON(), { model: "test-model", level: "high", profile: "Codex" });
        session.model = "test-model"; session.effort = "high"; return json(route, { ok: true });
      }
      if (endpoint.endsWith("/sessions/adapter-proof") && request.method() === "GET") return json(route, session);
      return respond(route);
    };
    const view = await openPage(browser, baseUrl, fixture, { viewport: { width, height: width === 390 ? 844 : 1000 }, isMobile: width < 1024 });
    const { page } = view;
    try {
      await page.goto(baseUrl);
      if (width < 1024) await page.getByRole("button", { name: "Session Controls", exact: true }).click();
      const controls = width < 1024 ? page.getByRole("dialog") : page.getByRole("complementary", { name: "Session Controls", exact: true });
      await controls.getByRole("button", { name: "Model", exact: true }).click();
      await pickModel(page, "Codex", /test-model/);
      const block = page.getByLabel("Install Adapter");
      await block.waitFor();
      const shot = (state) => page.screenshot({ path: path.join(output, `3785-${width}-${state}.png`), animations: "disabled" });
      await shot("offer");
      assert.equal(attempts, 0);
      await block.getByRole("button", { name: "Install", exact: true }).click();
      await block.getByRole("button", { name: "Installing…" }).waitFor(); await shot("installing");
      release();
      await block.getByText("Download failed").waitFor(); await shot("failed");
      await block.getByRole("button", { name: "Install", exact: true }).click();
      await block.waitFor({ state: "detached" });
      await controls.getByRole("button", { name: "Model", exact: true }).getByText(/test-model/).waitFor();
      await shot("selected");
      assert.equal(attempts, 2);
      assert.deepEqual(view.pageErrors, []);
      console.log(`PASS ${width}`);
    } finally { await view.context.close(); }
  }
} finally { await browser.close(); await server.close(); }
